from . import _

import os
import urllib.request
from urllib.parse import urlparse

from Components.config import config
from Components.Task import Job, PythonTask, job_manager
from Screens.MessageBox import MessageBox
from Tools import Notifications

from .Variables import REQUEST_USER_AGENT

EXTENSIONS = (".ts", ".mkv", ".mp4", ".avi", ".m4v", ".mov", ".mpg", ".mpeg", ".webm", ".flv")
CONTENT_TYPES = {"video/mp2t": ".ts", "video/x-matroska": ".mkv", "video/mp4": ".mp4", "video/x-msvideo": ".avi", "video/webm": ".webm"}
CHUNK_SIZE = 256 * 1024


def splitHeaders(url):
	# A service URL can carry HTTP headers after "#", e.g. "http://host/file.mkv#User-Agent=xxx".
	url, _sep, extra = url.partition("#")
	headers = {"User-Agent": REQUEST_USER_AGENT}
	for item in extra.split("&"):
		key, sep, value = item.partition("=")
		if sep and key:
			headers[key] = value
	return url, headers


def safeFilename(title):
	name = "".join("_" if c in '/\\:*?"<>|' or ord(c) < 32 else c for c in title).strip(" .")
	return name[:200] or "download"


def downloadFolder():
	return config.usage.default_path.value


def confirmDownload(session, getUrl, title):
	# getUrl is called only after the user confirms, as resolving the URL may need the portal.
	def answered(answer):
		if answer:
			try:
				error = startDownload(getUrl(), title)
			except Exception as e:
				error = str(e)
			if error:
				session.open(MessageBox, _("Download failed:\n%s") % error, MessageBox.TYPE_ERROR)
			else:
				session.open(MessageBox, _("The download has been added to the task list."), MessageBox.TYPE_INFO, timeout=5)
	session.openWithCallback(answered, MessageBox, _("Download \"%s\" to %s?") % (title, downloadFolder()))


def startDownload(url, title):
	folder = downloadFolder()
	if not os.path.isdir(folder) or not os.access(folder, os.W_OK):
		return _("The movie location %s is not available.") % folder
	job_manager.AddJob(DownloadJob(url, title, folder), onSuccess=downloadFinished, onFail=downloadFailed)
	return None


def downloadFinished(job):
	print("[M3UIPTV][Downloader] Finished: %s" % os.path.join(job.folder, job.filename))
	Notifications.AddPopup(_("Download finished:\n%s") % job.filename, MessageBox.TYPE_INFO, 10, "M3UIPTVDownload")


def downloadFailed(job, task, problems):
	print("[M3UIPTV][Downloader] Failed: %s: %s" % (job.title, problems[0].getErrorMessage(task)))
	Notifications.AddPopup(_("Download failed:\n%s\n%s") % (job.title, problems[0].getErrorMessage(task)), MessageBox.TYPE_ERROR, 15, "M3UIPTVDownload")
	return False


class DownloadJob(Job):
	def __init__(self, url, title, folder):
		Job.__init__(self, _("Download: %s") % title)
		self.title = title
		self.folder = folder
		self.filename = None
		DownloadTask(self, url)


class DownloadTask(PythonTask):
	def __init__(self, job, url):
		PythonTask.__init__(self, job, _("Downloading"))
		self.url = url

	def work(self):
		# Runs in a thread. Returns None on success or an error message.
		url, headers = splitHeaders(self.url)
		print("[M3UIPTV][Downloader] Start: %s: %s" % (self.job.title, url))
		partPath = None
		try:
			with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
				size = int(response.headers.get("Content-Length") or 0)
				ext = os.path.splitext(urlparse(response.geturl()).path)[1].lower()
				if ext not in EXTENSIONS:
					ext = CONTENT_TYPES.get(response.headers.get_content_type(), ".ts")
				stat = os.statvfs(self.job.folder)
				if size and size > stat.f_bavail * stat.f_frsize:
					return _("Not enough free space in %s.") % self.job.folder
				path = self.uniquePath(os.path.join(self.job.folder, safeFilename(self.job.title)), ext)
				print("[M3UIPTV][Downloader] Response: %s %s, type %s, size %s, saving to %s" % (response.status, response.geturl(), response.headers.get_content_type(), size or "unknown", path))
				partPath = path + ".part"
				done = 0
				with open(partPath, "wb") as f:
					while not self.aborted:
						chunk = response.read(CHUNK_SIZE)
						if not chunk:
							break
						f.write(chunk)
						done += len(chunk)
						if size:
							self.pos = done * 100 // size
			if self.aborted:
				os.remove(partPath)
				return _("Cancelled upon user request")
			if size and done < size:
				os.remove(partPath)
				return _("The download was incomplete.")
			if not done:
				os.remove(partPath)
				return _("The server sent no data.")
			os.rename(partPath, path)
			self.job.filename = os.path.basename(path)
		except Exception as e:
			if partPath and os.path.exists(partPath):
				os.remove(partPath)
			return str(e)
		return None

	def uniquePath(self, base, ext):
		path = base + ext
		count = 2
		while os.path.exists(path) or os.path.exists(path + ".part"):
			path = "%s (%d)%s" % (base, count, ext)
			count += 1
		return path
