from os import listdir, path, readlink, remove, symlink, makedirs as os_makedirs
from requests import get
from shutil import rmtree
from concurrent.futures import ThreadPoolExecutor

from Components.config import config

from .Variables import REQUEST_USER_AGENT

MAX_PICON_WORKERS = 16
DEFAULT_PICON_WORKERS = 8


def getPiconPath():
	try:
		from Components.Renderer.Picon import lastPiconPath, searchPaths
	except ImportError:
		try:
			from Components.Renderer.Picon import piconLocator
			lastPiconPath = piconLocator.activePiconPath
			searchPaths = piconLocator.searchPaths
		except ImportError:
			lastPiconPath = None
			searchPaths = None
	if searchPaths and len(searchPaths) == 1:
		return searchPaths[0]
	return lastPiconPath or config.plugins.m3uiptv.fallback_picon_loc.value or "/picon"


class Fetcher():
	def __init__(self, provider):
		self.piconDir = getPiconPath()
		self.provider = provider
		self.pluginPiconDir = path.join(self.piconDir, "m3uiptv", self.provider.scheme)
		self.downloaded = []
		self.maxthreads = self.provider.picon_threads or config.plugins.m3uiptv.picon_threads.value
		if not 1 <= self.maxthreads <= MAX_PICON_WORKERS:  # legacy values were 50-1000
			self.maxthreads = DEFAULT_PICON_WORKERS
		print("[Fetcher] MAX PICON DOWNLOAD THREADS = %i" % self.maxthreads)

	def downloadURL(self, url, success, fail=None):
		try:
			db = self.provider.picon_database if self.provider.picon_gen_strategy == 0 else self.provider.picon_sref_database
			file = db[url][0] + ".png"
			if not path.exists(piconname := path.join(self.pluginPiconDir, file)):
				response = get(url, timeout=5, headers={"User-Agent": REQUEST_USER_AGENT})
				response.raise_for_status()
				content = response.content
				# Servers often send a wrong or parametrised content-type, so check the PNG signature instead
				if not content.startswith(b"\x89PNG"):
					if callable(fail):
						fail("Not a PNG image (content type: %s), Link: %s" % (response.headers.get("content-type"), url))
					return
				with open(piconname, "wb") as f:
					f.write(content)
			success((url, file))
		except Exception as error:
			if callable(fail):
				fail("%s, Link: %s" % (error, url))

	def fetchall(self):
		db = self.provider.picon_database if self.provider.picon_gen_strategy == 0 else self.provider.picon_sref_database
		if db:
			os_makedirs(self.pluginPiconDir, exist_ok=True)
			urls = list(db)
			print("[Fetcher] fetching %i picons" % len(urls))
			with ThreadPoolExecutor(max_workers=self.maxthreads) as executor:
				for future in [executor.submit(self.downloadURL, url, self.success, self.failure) for url in urls]:
					try:
						future.result()
					except Exception as error:
						print("[Fetcher] Error: %s" % error)
			print("[Fetcher] all fetched: %i of %i succeeded" % (len(self.downloaded), len(urls)))

	def success(self, file):
		self.downloaded.append(file)

	def failure(self, error):
		print("[Fetcher] Error: %s" % error)

	def createSoftlinks(self):
		for url, file in self.downloaded:
			filepath = path.join(self.pluginPiconDir, file)
			for ch_name in (self.provider.picon_database[url] if self.provider.picon_gen_strategy == 0 else self.provider.picon_sref_database[url]):
				try:
					softlinkpath = path.join(self.piconDir, ch_name + ".png")
					svgpath = path.join(self.piconDir, ch_name + ".svg")
					islink = path.islink(softlinkpath)
					# isfile follows symbolic links so we need to check this is not a symbolic link first
					# or if user.svg exists do not write symbolic link
					if not islink and path.isfile(softlinkpath) or path.isfile(svgpath):
						continue  # if a file exists here don't touch it, it is not ours
					if islink:
						if readlink(softlinkpath) == filepath:
							continue
						remove(softlinkpath)
					symlink(filepath, softlinkpath)
				except OSError as error:
					print("[Fetcher] Softlink error for %s: %s" % (ch_name, error))

	def removeall(self):
		if path.exists(self.piconDir):
			for f in listdir(self.piconDir):
				item = path.join(self.piconDir, f)
				if path.islink(item) and self.pluginPiconDir in readlink(item):
					remove(item)
		if path.exists(self.pluginPiconDir):
			rmtree(self.pluginPiconDir)
