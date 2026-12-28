from . import _

import os
import re
import urllib.request
from time import sleep, time
from urllib.parse import unquote, urljoin, urlparse

from Components.config import config
from Components.Task import Job, PythonTask, job_manager
from Screens.MessageBox import MessageBox
from Tools import Notifications

from .Variables import REQUEST_USER_AGENT

EXTENSIONS = (".ts", ".mkv", ".mp4", ".avi", ".m4v", ".mov", ".mpg", ".mpeg", ".webm", ".flv")
CONTENT_TYPES = {"video/mp2t": ".ts", "video/x-matroska": ".mkv", "video/mp4": ".mp4", "video/x-msvideo": ".avi", "video/webm": ".webm"}
CHUNK_SIZE = 256 * 1024
MIN_FREE_SPACE = 100 * 1024 * 1024  # a download of unknown size must not fill the disk and break recordings


def splitHeaders(url):
	# A service URL can carry HTTP headers after "#", e.g. "http://host/file.mkv#User-Agent=xxx".
	url, _sep, extra = url.partition("#")
	url = url.replace("%3a", ":")
	headers = {"User-Agent": REQUEST_USER_AGENT}
	for item in extra.split("&"):
		key, sep, value = item.partition("=")
		if sep and key:
			headers[key] = unquote(value)  # ":" and "&" are escaped in service references
	return url, headers


def safeFilename(title):
	name = "".join("_" if c in '/\\:*?"<>|' or ord(c) < 32 else c for c in title).strip(" .")
	return name.encode("utf-8")[:230].decode("utf-8", "ignore") or "download"  # file names are limited in bytes


def downloadFolder():
	if config.plugins.m3uiptv.download_location.value == "custom":
		return config.plugins.m3uiptv.download_folder.value
	return config.usage.default_path.value


def confirmDownload(session, getUrl, title, duration=None):
	# getUrl is called only after the user confirms, as resolving the URL may need the portal. It returns the URL,
	# or a function giving the URL when the download starts (catch-up URLs can depend on the current time).
	# duration is the length in seconds of a catch-up event: its stream may not end by itself.
	def answered(answer):
		if answer:
			try:
				error = startDownload(getUrl(), title, duration)
			except Exception as e:
				error = str(e)
			if error:
				session.open(MessageBox, _("Download failed:\n%s") % error, MessageBox.TYPE_ERROR)
			else:
				session.open(MessageBox, _("The download has been added to the task list."), MessageBox.TYPE_INFO, timeout=5)
	session.openWithCallback(answered, MessageBox, _("Download \"%s\" to %s?") % (title, downloadFolder()))


def startDownload(url, title, duration=None):
	folder = downloadFolder()
	if not os.path.isdir(folder) or not os.access(folder, os.W_OK):
		return _("The download folder %s is not available.") % folder
	job_manager.AddJob(DownloadJob(url, title, folder, duration), onSuccess=downloadFinished, onFail=downloadFailed)
	return None


def downloadFinished(job):
	print("[M3UIPTV][Downloader] Finished: %s" % os.path.join(job.folder, job.filename))
	if not config.plugins.m3uiptv.download_notify.value:
		return
	if job.short:
		text = _("Download finished, but it is shorter than the event:\n%s") % job.filename
	else:
		text = _("Download finished:\n%s") % job.filename
	Notifications.AddPopup(text, MessageBox.TYPE_INFO, 10, "M3UIPTVDownload")


def downloadFailed(job, task, problems):
	print("[M3UIPTV][Downloader] Failed: %s: %s" % (job.title, problems[0].getErrorMessage(task)))
	Notifications.AddPopup(_("Download failed:\n%s\n%s") % (job.title, problems[0].getErrorMessage(task)), MessageBox.TYPE_ERROR, 15, "M3UIPTVDownload")
	return False


class DownloadError(Exception):
	pass


class TransportStreamClock:
	# Measures the playing time of an MPEG-TS stream from its PCR timestamps.
	def __init__(self):
		self.rest = b""
		self.pid = None
		self.last = None
		self.ticks = 0

	def feed(self, data):
		data = self.rest + data
		pos = 0
		while pos + 188 <= len(data):
			if data[pos] != 0x47:  # lost sync
				pos = data.find(b"\x47", pos + 1)
				if pos < 0:
					pos = len(data)
				continue
			if data[pos + 3] & 0x20 and data[pos + 4] >= 7 and data[pos + 5] & 0x10:  # the packet has a PCR
				pid = (data[pos + 1] & 0x1f) << 8 | data[pos + 2]
				if self.pid is None:
					self.pid = pid
				if pid == self.pid:
					value = data[pos + 6] << 25 | data[pos + 7] << 17 | data[pos + 8] << 9 | data[pos + 9] << 1 | data[pos + 10] >> 7
					if self.last is not None:
						step = (value - self.last) & 0x1ffffffff  # the counter wraps at 33 bits
						if step < 10 * 90000:  # anything longer is a discontinuity
							self.ticks += step
					self.last = value
			pos += 188
		self.rest = data[pos:]

	@property
	def seconds(self):
		return self.ticks / 90000


class DownloadJob(Job):
	def __init__(self, url, title, folder, duration=None):
		Job.__init__(self, _("Download: %s") % title)
		self.title = title
		self.folder = folder
		self.filename = None
		self.short = False
		DownloadTask(self, url, duration)


class DownloadTask(PythonTask):
	def __init__(self, job, url, duration):
		PythonTask.__init__(self, job, _("Downloading"))
		self.url = url
		self.duration = duration

	def work(self):
		# Runs in a thread. Returns None on success or an error message.
		self.file = None
		self.path = None
		try:
			url, self.headers = splitHeaders(self.url() if callable(self.url) else self.url)
			print("[M3UIPTV][Downloader] Start: %s: %s" % (self.job.title, url))
			try:
				with self.open(url) as response:
					first = response.read(CHUNK_SIZE)
					if first.lstrip(b"\xef\xbb\xbf \r\n").startswith(b"#EXTM3U"):
						self.downloadHls(response.geturl(), first + response.read())
					else:
						self.downloadFile(response, first)
			finally:
				if self.file:
					self.file.close()
			if not self.path:
				raise DownloadError(_("The server sent no data."))
			os.rename(self.path + ".part", self.path)
			self.job.filename = os.path.basename(self.path)
		except Exception as e:
			if self.path and os.path.exists(self.path + ".part"):
				os.remove(self.path + ".part")
			return str(e)
		return None

	def open(self, url):
		if not url.startswith(("http://", "https://")):
			raise DownloadError(_("Only HTTP streams can be downloaded."))
		return urllib.request.urlopen(urllib.request.Request(url, headers=self.headers), timeout=30)

	def checkAborted(self):
		if self.aborted:
			raise DownloadError(_("Cancelled upon user request"))

	def checkFreeSpace(self, needed=0):
		stat = os.statvfs(self.job.folder)
		if stat.f_bavail * stat.f_frsize < max(needed, MIN_FREE_SPACE):
			raise DownloadError(_("Not enough free space in %s.") % self.job.folder)

	def write(self, data):
		self.checkFreeSpace()
		self.file.write(data)

	def createFile(self, ext):
		base = os.path.join(self.job.folder, safeFilename(self.job.title))
		path = base + ext
		count = 2
		while os.path.exists(path) or os.path.exists(path + ".part"):
			path = "%s (%d)%s" % (base, count, ext)
			count += 1
		print("[M3UIPTV][Downloader] Saving to %s" % path)
		self.path = path
		self.file = open(path + ".part", "wb")

	def downloadFile(self, response, chunk):
		if not chunk:
			return
		size = int(response.headers.get("Content-Length") or 0)
		contentType = response.headers.get_content_type()
		ext = os.path.splitext(urlparse(response.geturl()).path)[1].lower()
		if ext not in EXTENSIONS:
			ext = CONTENT_TYPES.get(contentType, ".ts")
		print("[M3UIPTV][Downloader] Response: %s %s, type %s, size %s" % (response.status, response.geturl(), contentType, size or "unknown"))
		if size:
			self.checkFreeSpace(size)
		self.createFile(ext)
		clock = TransportStreamClock() if self.duration and ext == ".ts" else None
		started = time()
		done = 0
		complete = False
		while chunk:
			self.checkAborted()
			self.write(chunk)
			done += len(chunk)
			if clock:
				clock.feed(chunk)
			if clock and clock.seconds >= self.duration:
				complete = True
				break
			# an endless stream without timestamps can only be limited by the time spent receiving it
			if self.duration and not size and not (clock and clock.ticks) and time() - started > self.duration + 60:
				break
			if size:
				self.pos = done * 100 // size
			elif clock:
				self.pos = int(clock.seconds * 100 / self.duration)
			try:
				chunk = response.read(CHUNK_SIZE)
			except OSError:
				if size or not self.duration:
					raise
				break  # a catch-up stream which stopped sending
		if size and done < size and not complete:
			raise DownloadError(_("The download was incomplete."))
		if clock and clock.ticks:
			self.job.short = clock.seconds < self.duration * 0.9

	def fetch(self, url):
		for attempt in (1, 2, 3):
			self.checkAborted()
			try:
				with self.open(url) as response:
					return response.read(), response.geturl()
			except OSError:
				if attempt == 3:
					raise
				sleep(1)

	def selectVariant(self, url, lines):
		# returns the URL of the stream with the wanted quality in a master playlist
		variants = []
		for index, line in enumerate(lines):
			if line.startswith("#EXT-X-STREAM-INF:"):
				bandwidth = re.search(r"[:,]BANDWIDTH=(\d+)", line)
				audio = re.search(r'AUDIO="([^"]*)"', line)
				uri = next((x for x in lines[index + 1:] if not x.startswith("#")), None)
				if uri:
					variants.append((int(bandwidth.group(1)) if bandwidth else 0, uri, audio and audio.group(1)))
		if not variants:
			raise DownloadError(_("The server sent no data."))
		select = min if config.plugins.m3uiptv.download_quality.value == "lowest" else max
		_bandwidth, uri, audio = select(variants, key=lambda x: x[0])
		if audio and any(x.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in x and 'GROUP-ID="%s"' % audio in x and "URI=" in x for x in lines):
			raise DownloadError(_("Streams with separate audio cannot be downloaded."))
		return urljoin(url, uri)

	def downloadHls(self, url, playlist):
		nextSequence = None
		seconds = 0
		lastNew = time()
		while True:
			lines = [x.strip() for x in playlist.decode("utf-8-sig", "replace").splitlines() if x.strip()]
			if any(x.startswith("#EXT-X-STREAM-INF:") for x in lines):
				playlist, url = self.fetch(self.selectVariant(url, lines))
				continue
			sequence = 0
			target = 10
			length = 0
			ended = False
			init = None
			segments = []
			for line in lines:
				if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
					sequence = int(line.split(":", 1)[1])
				elif line.startswith("#EXT-X-TARGETDURATION:"):
					target = float(line.split(":", 1)[1])
				elif line.startswith("#EXT-X-KEY:") and "METHOD=NONE" not in line:
					raise DownloadError(_("Encrypted streams cannot be downloaded."))
				elif line.startswith("#EXT-X-BYTERANGE:"):
					raise DownloadError(_("This type of stream cannot be downloaded."))
				elif line.startswith("#EXT-X-MAP:"):
					match = re.search(r'URI="([^"]*)"', line)
					init = match and urljoin(url, match.group(1))
				elif line.startswith("#EXTINF:"):
					length = float(line[8:].split(",")[0])
				elif line == "#EXT-X-ENDLIST":
					ended = True
				elif not line.startswith("#"):
					segments.append((sequence, length, urljoin(url, line)))
					sequence += 1
			if not ended and not self.duration:
				raise DownloadError(_("Live streams cannot be downloaded."))
			new = [x for x in segments if nextSequence is None or x[0] >= nextSequence]
			for index, (sequence, length, segment) in enumerate(new):
				data = self.fetch(segment)[0]
				if not self.file:
					self.createFile(".mp4" if init else ".ts")
					if init:
						self.write(self.fetch(init)[0])
				self.write(data)
				nextSequence = sequence + 1
				seconds += length
				if self.duration:
					self.pos = min(int(seconds * 100 / self.duration), 100)
					if seconds >= self.duration:
						return
				else:
					self.pos = (index + 1) * 100 // len(new)
			if ended:
				break
			# the playlist of a catch-up stream may grow while it is downloaded
			if new:
				lastNew = time()
			elif time() - lastNew > max(60, target * 3):
				break
			waitUntil = time() + max(1, target / 2)
			while time() < waitUntil:
				self.checkAborted()
				sleep(0.5)
			playlist, url = self.fetch(url)
		if self.duration:
			self.job.short = seconds < self.duration * 0.9
