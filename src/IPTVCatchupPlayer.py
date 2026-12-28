# for localized messages
from . import _

from enigma import eServiceReference, eTimer, iPlayableService
from Screens.InfoBar import InfoBar, MoviePlayer
from Screens.MinuteInput import MinuteInput
from Screens.Screen import ScreenSummary
from Screens.MessageBox import MessageBox
from Components.ServiceEventTracker import ServiceEventTracker
from Components.Sources.Progress import Progress
from Components.Label import Label
from Components.Sources.StaticText import StaticText
from Components.MultiContent import MultiContentEntryPixmapAlphaBlend
from Components.config import config
from Components.ActionMap import NumberActionMap, HelpableActionMap
from Tools.BoundFunction import boundFunction
from Tools.Directories import resolveFilename, SCOPE_CURRENT_SKIN
from Tools.LoadPixmap import LoadPixmap
from Tools import Notifications
from .IPTVProcessor import constructCatchUpUrl
from .Variables import HISILICON_4097
from .IPTVProviders import processService as processIPTVService
from .Downloader import confirmDownload
from time import localtime, strftime, time
import datetime
import re

try:
	from Screens.InfoBarGenerics import resumePointsInstance
	saveResumePoints = resumePointsInstance.saveResumePoints
	resumePointCache = resumePointsInstance.resumePointCache
except ImportError:
	from Screens.InfoBarGenerics import saveResumePoints, resumePointCache
try:
	from Screens.EpgSelectionGrid import EPGSelectionGrid
except ImportError:
	EPGSelectionGrid = None
try:
	from Screens.EpgSelectionSingle import EPGSelectionSingle
except ImportError:
	EPGSelectionSingle = None
try:
	from Plugins.Extensions.GraphMultiEPG.GraphMultiEpg import EPGList, GraphMultiEPG
except ImportError:
	EPGList = None
	GraphMultiEPG = None

# openATV
try:
	from Screens.EpgSelection import EPGSelection
except ImportError:
	EPGSelection = None


def injectCatchupInEPG():
	if EPGSelectionGrid:
		EPGSelectionGrid.catchupPlayerFunc = playM3UIPTVArchiveEntry

	if EPGSelectionSingle:
		EPGSelectionSingle.catchupPlayerFunc = playM3UIPTVArchiveEntry

	if EPGSelection:
		EPGSelection.catchupPlayerFunc = playM3UIPTVArchiveEntry

	if EPGList:
		if injectCatchupIconGMEPG not in EPGList.buildEntryExtensionFunctions:
			EPGList.buildEntryExtensionFunctions.append(injectCatchupIconGMEPG)
		__init_pli_orig__ = EPGList.__init__

		def __init_pli_new__(self, *args, **kwargs):
			self.catchUpIcon = LoadPixmap(resolveFilename(SCOPE_CURRENT_SKIN, "epg/catchup.png"))
			if not self.catchUpIcon:
				self.catchUpIcon = LoadPixmap("/usr/lib/enigma2/python/Plugins/SystemPlugins/M3UIPTV/catchup.png")
			__init_pli_orig__(self, *args, **kwargs)
		EPGList.__init__ = __init_pli_new__

	injectDownloadInEPG()

	if GraphMultiEPG:
		__old_GraphMultiEPG_init__ = GraphMultiEPG.__init__

		def __new_GraphMultiEPG_init__(self, *args, **kwargs):
			GraphMultiEPG.playArchiveEntry = playArchiveEntry
			__old_GraphMultiEPG_init__(self, *args, **kwargs)
			self["CatchUpActions"] = HelpableActionMap(self, "M3UIPTVPlayActions",
			{
				"play": (self.playArchiveEntry, _("Play Archive")),
			}, -2)

		GraphMultiEPG.__init__ = __new_GraphMultiEPG_init__


def injectDownloadInEPG():
	try:  # the base class of all the EPG screens
		from Screens.EpgSelectionBase import EPGSelectionBase as EPGBase
	except ImportError:
		EPGBase = EPGSelection

	for screen in (EPGBase, GraphMultiEPG):
		if screen and not screen.__dict__.get("_m3uiptv_download_injected"):
			screen._m3uiptv_download_injected = True
			injectDownloadActions(screen)


def injectDownloadActions(screen):
	__old_init__ = screen.__init__

	def __new_init__(self, *args, **kwargs):
		__old_init__(self, *args, **kwargs)
		# above the timer actions, which still get the key when there is nothing to download
		self["M3UIPTVDownloadActions"] = HelpableActionMap(self, "InfobarInstantRecord",
		{
			"ShortRecord": (boundFunction(downloadEPGEntry, self), _("Download catchup event")),
			"LongRecord": (boundFunction(downloadEPGEntry, self), _("Download catchup event")),
		}, -2)

	screen.__init__ = __new_init__


def downloadEPGEntry(screen):
	# Returns 0 when not applicable so the key falls through to the default action.
	current = screen["list"].getCurrent()
	event, service = current[:2] if current else (None, None)
	if not event or not service or "catchupdays=" not in service.toString():
		return 0
	match = re.search(r"catchupdays=(\d+)", service.toString())
	now = time()
	stime = event.getBeginTime()
	etime = stime + event.getDuration()
	if not match or etime > now or now - stime > datetime.timedelta(days=int(match.group(1))).total_seconds():
		return 0

	start, end = downloadRange(stime, etime)

	def getUrl():
		sref = processIPTVService(service, None, event)[0].toString()
		url = sref.split(":")[10]
		orig_sref = service.toString()

		def build():
			return catchupDownloadUrl(sref, orig_sref, url, start, end)

		if not build():
			raise Exception(_("This catchup event cannot be downloaded."))
		return build

	confirmDownload(screen.session, getUrl, downloadTitle(event, stime), end - start)
	return 1


def downloadRange(stime, etime):
	# the event times with the configured margins, but not beyond what has been broadcast
	start = stime - config.plugins.m3uiptv.download_margin_before.value * 60
	end = max(etime, min(etime + config.plugins.m3uiptv.download_margin_after.value * 60, int(time())))
	return start, end


def downloadTitle(event, stime):
	return "%s - %s" % (event.getEventName(), strftime("%Y-%m-%d %H%M", localtime(stime)))


def catchupDownloadUrl(sref, orig_sref, url, stime, etime):
	# sref is the resolved reference and url its URL. Returns None when the catch-up type gives no archive URL of
	# its own (e.g. Stalker), as downloading the URL would record the live stream.
	source = sref if "catchuptype=" in sref else orig_sref  # a "catchup-source" URL has no catch-up type of its own
	result = constructCatchUpUrl(source, url, stime, etime, etime - stime)
	archive = result.partition("#")[0].replace("%3a", ":")
	if not archive.startswith(("http://", "https://")) or archive == url.partition("#")[0].replace("%3a", ":"):
		return None
	return result


def injectCatchupIconGMEPG(res, obj, service, service_name, events, picon, serviceref):
	r2 = obj.event_rect
	left = r2.left()
	top = r2.top()
	width = r2.width()
	if events:
		start = obj.time_base + obj.offs * obj.time_epoch * 60
		end = start + obj.time_epoch * 60
		now = time()
		for ev in events:
			stime = ev[2]
			duration = ev[3]
			xpos, ewidth = obj.calcEntryPosAndWidthHelper(stime, duration, start, end, width)
			if "catchupdays=" in service and stime < now and obj.catchUpIcon:
				pix_size = obj.catchUpIcon.size()
				pix_width = pix_size.width()
				pix_height = pix_size.height()
				match = re.search(r"catchupdays=(\d*)", service)
				catchup_days = int(match.groups(1)[0])
				if now - stime <= datetime.timedelta(days=catchup_days).total_seconds():
					res.append(MultiContentEntryPixmapAlphaBlend(
						pos=(left + xpos + ewidth - pix_width - 10, top + 10),
						size=(pix_width, pix_height),
						png=obj.catchUpIcon,
						flags=0))


class ServiceRestorer:
	# Navigation's own "tuner still releasing from a just-stopped stream" retry
	# only arms when the previous service reference still has "://" in it at
	# the moment playService() is called - which isn't reliably the case right
	# after a catchup/VoD stream closes. Retry the restore ourselves a few
	# times, since the tuner may not have fully released yet.
	#
	# getCurrentlyPlayingServiceReference() flips to non-None as soon as
	# playService() is issued, regardless of whether the tune actually took -
	# while the tuner is still releasing, Navigation can silently fail to
	# start the service while still recording it as "current". So it can't be
	# used to decide when to stop retrying; keep reissuing playService() on
	# the same cadence (it's a cheap no-op once the service is genuinely
	# already playing) until evUpdatedInfo/evVideoSizeChanged arrives or
	# attempts run out.
	MAX_ATTEMPTS = 14
	RETRY_DELAY = 700  # ms
	START_TIMEOUT = 3000  # ms

	def __init__(self, session, ref, on_done=None):
		if ref is None:
			if on_done:
				on_done()
			return
		self.session = session
		self.ref = ref
		self.on_done = on_done
		self.attempts = 0
		self.finished = False
		self.timer = eTimer()
		self.timer.callback.append(self.__attempt)
		self.session.nav.event.append(self.__onServiceEvent)
		self.timer.start(0, True)

	def __attempt(self):
		self.attempts += 1
		self.session.nav.playService(self.ref)
		if self.attempts < self.MAX_ATTEMPTS:
			self.timer.start(self.RETRY_DELAY, True)
		else:
			self.timer.start(self.START_TIMEOUT, True)

	def __onServiceEvent(self, ev):
		# evVideoSizeChanged only fires when the decoded resolution actually
		# changes, so it can't be relied on alone - a restored service with
		# the same resolution as whatever was last on screen would never
		# trigger it, leaving evUpdatedInfo as the only reliable signal.
		if ev in (iPlayableService.evUpdatedInfo, iPlayableService.evVideoSizeChanged):
			self.__finish()

	def __finish(self):
		if self.finished:
			return
		self.finished = True
		self.timer.stop()
		self.session.nav.event.remove(self.__onServiceEvent)
		if self.on_done:
			self.on_done()


def playM3UIPTVArchiveEntry(self, event, service, start_offset=0):
	stime = event.getBeginTime()
	duration = event.getDuration()
	playref, old_ref, is_dynamic, catchup_ref_type = processIPTVService(service, None, event)
	sref = playref.toString()
	sref_split = sref.split(":")
	url = sref_split[10:][0]
	# The player always keeps the original event start/end; start_offset only
	# moves the initial play position inside the event.
	play_start = stime + start_offset
	playref = constructCompleteCatchupSref(catchup_ref_type, service.toString(), url, play_start, stime + duration, duration - start_offset)
	playref.setName(event.getEventName())
	infobar = InfoBar.instance
	if infobar:
		LastService = infobar.session.nav.getCurrentServiceReferenceOriginal()
		infobar.session.open(CatchupPlayer, playref, sref_ret=sref, slist=infobar.servicelist, lastservice=LastService, event=event, orig_url=url, start_orig=stime, end_org=stime + duration, duration=duration, catchup_ref_type=catchup_ref_type, orig_sref=service.toString(), start_offset=start_offset)


def injectCatchupInInfoBar():
	if getattr(InfoBar, "_m3uiptv_rewind_injected", False):
		return
	InfoBar._m3uiptv_rewind_injected = True
	__old_infobar_init__ = InfoBar.__init__

	def __new_infobar_init__(self, *args, **kwargs):
		__old_infobar_init__(self, *args, **kwargs)
		self["M3UIPTVRewindActions"] = HelpableActionMap(self, "M3UIPTVPlayActions",
		{
			"rewind": (lambda: catchupFromCurrentEvent(self), _("Start catchup 1 minute back")),
		}, 1)

	InfoBar.__init__ = __new_infobar_init__


def catchupFromCurrentEvent(infobar):
	# Returns 0 when not applicable so the key falls through to the default action.
	nav = infobar.session.nav
	service = nav.getCurrentServiceReferenceOriginal()
	if not service or "catchupdays=" not in service.toString():
		return 0
	info = infobar.session.nav.getCurrentService() and infobar.session.nav.getCurrentService().info()
	event = info and info.getEvent(0)
	if not event:
		return 0
	now = time()
	stime = event.getBeginTime()
	duration = event.getDuration()
	if stime > now or now >= stime + duration:
		return 0
	match = re.search(r"catchupdays=(\d*)", service.toString())
	if not match or now - stime > datetime.timedelta(days=int(match.group(1))).total_seconds():
		return 0
	start_offset = max(0, int(now - 60 - stime))
	playM3UIPTVArchiveEntry(infobar, event, service, start_offset)
	return 1


def constructCompleteCatchupSref(catchup_service_type, sref, url_play, stime, etime, duration):
	url = constructCatchUpUrl(sref, url_play, stime, etime, duration)
	split_ref = sref.split(":")
	split_ref[0] = str(catchup_service_type)
	result_sref = ":".join(split_ref[:10]) + ":" + url.replace(":", "%3a")
	return eServiceReference(result_sref)


class CatchupPlayer(MoviePlayer):
	def __init__(self, session, service, sref_ret="", slist=None, lastservice=None, event=None, orig_sref="", orig_url="", start_orig=0, end_org=0, duration=0, catchup_ref_type=4097, start_offset=0):
		MoviePlayer.__init__(self, session, service=service, slist=slist, lastservice=lastservice)
		self.skinName = ["CatchupPlayer", "ArchiveMoviePlayer", "MoviePlayer"]
		self["NumberSeekActions"] = NumberActionMap(["NumberActions"],
		{
			"1": self.numberSeek,
			"3": self.numberSeek,
			"4": self.numberSeek,
			"6": self.numberSeek,
			"7": self.numberSeek,
			"9": self.numberSeek,
		}, -10)  # noqa: E123
		self.onPlayStateChanged.append(self.__playStateChanged)
		self["progress"] = Progress()
		self["progress_summary"] = Progress()
		self.seek_steps = [15, 30, 60, 180, 300, 600, 1200]
		self.current_seek_step = 0
		self.current_seek_step_multiplier = 1
		self.skip_progress_update = False
		self.progress_change_interval = 1000
		self.catchup_ref_type = catchup_ref_type
		self.event = event
		self.orig_sref = orig_sref
		self.duration = duration
		self.orig_url = orig_url
		self.sref_ret = sref_ret
		self.start_orig = start_orig
		self.end_orig = end_org
		self.start_curr = start_orig + start_offset
		self.duration_curr = duration - start_offset
		self.current_time_manual = 0
		self.allow_eof = False
		self.eof_timer = eTimer()
		self.eof_timer.callback.append(self.onEofTimer)
		self.progress_timer = eTimer()
		self.progress_timer.callback.append(self.onProgressTimer)
		self.progress_timer.start(self.progress_change_interval)
		self.seek_timer = eTimer()
		self.seek_timer.callback.append(self.onSeekRequest)
		self.seekTo_pos = start_offset
		self.invoked_seek_stime = -1
		self.resume_point = None
		self.isSeeking = bool(start_offset)
		self["progress"].value = 0
		self["progress_summary"].value = 0
		self["time_info"] = Label("")
		self["time_elapsed"] = Label("")
		self["time_duration"] = Label("")
		self["time_remaining"] = Label("")
		self["time_info_summary"] = StaticText("")
		self["time_elapsed_summary"] = StaticText("")
		self["time_duration_summary"] = StaticText("")
		self["time_remaining_summary"] = StaticText("")
		self.onProgressTimer()
		self.__event_tracker = ServiceEventTracker(screen=self, eventmap={
			iPlayableService.evSeekableStatusChanged: self.__seekableStatusChanged,
			iPlayableService.evStart: self.__evServiceStart,
			iPlayableService.evEnd: self.__evServiceEnd, })
		self["SeekActions"].setEnabled(True)
		if self.catchup_ref_type == 1:
			self.__evServiceStart()

	def instantRecord(self, serviceRef=None):
		# Record downloads the whole event being played.
		start, end = downloadRange(self.start_orig, self.end_orig)

		def build():
			return catchupDownloadUrl(self.sref_ret, self.orig_sref, self.orig_url, start, end)

		if not self.event or not build():
			MoviePlayer.instantRecord(self, serviceRef)
		elif self.end_orig > time():
			self.session.open(MessageBox, _("The event can be downloaded after it has ended."), MessageBox.TYPE_INFO, timeout=5)
		else:
			confirmDownload(self.session, lambda: build, downloadTitle(self.event, self.start_orig), end - start)

	def setProgress(self, pos):
		r = self.duration - pos
		progress_val = i if (i := int((pos / self.duration) * 100)) and i >= 0 else 0
		self["progress"].value = progress_val
		self["progress_summary"].value = progress_val
		text = "-%d:%02d:%02d         %d:%02d:%02d         +%d:%02d:%02d" % (pos / 3600, pos % 3600 / 60, pos % 60, self.duration / 3600, self.duration % 3600 / 60, self.duration % 60, r / 3600, r % 3600 / 60, r % 60)
		self["time_info"].setText(text)
		self["time_info_summary"].setText(text)
		text_elapsed = "-%d:%02d:%02d" % (pos / 3600, pos % 3600 / 60, pos % 60)
		self["time_elapsed"].setText(text_elapsed)
		self["time_elapsed_summary"].setText(text_elapsed)
		text_duration = "%d:%02d:%02d" % (self.duration / 3600, self.duration % 3600 / 60, self.duration % 60)
		self["time_duration"].setText(text_duration)
		self["time_duration_summary"].setText(text_duration)
		text_remaining = "+%d:%02d:%02d" % (r / 3600, r % 3600 / 60, r % 60)
		self["time_remaining"].setText(text_remaining)
		self["time_remaining_summary"].setText(text_remaining)

	def invokeSeek(self, direction=0):
		self.seek_timer.stop()
		self.showAfterSeek()
		self.isSeeking = True
		if self.invoked_seek_stime == -1:
			curr_pos = self.start_curr + self.getPosition()
			self.invoked_seek_stime = curr_pos
		else:
			curr_pos = self.invoked_seek_stime
		p = curr_pos - self.start_orig
		if direction:  # if direction == 0 skip the incrementing stuff and use self.current_seek_step directly
			try:
				index = self.seek_steps.index(abs(self.current_seek_step))
				if index < len(self.seek_steps) - 1:
					self.current_seek_step = self.seek_steps[index + 1] * direction
				else:
					self.current_seek_step_multiplier += 1
			except ValueError:
				self.current_seek_step = self.seek_steps[0] * direction
		p += self.current_seek_step * self.current_seek_step_multiplier
		if p >= self.duration:
			p = self.duration
		if p < 0:
			p = 0
		self.seekTo_pos = p
		self.skip_progress_update = True
		self.setProgress(p)
		self.seek_timer.start(1000, 1)

	def onSeekRequest(self):
		self.seek_timer.stop()
		self.doSeekRelative(self.seekTo_pos)
		self.skip_progress_update = False
		self.current_seek_step = 0
		self.current_seek_step_multiplier = 1

	def onEofTimer(self):
		self.eof_timer.stop()
		self.allow_eof = True

	def onProgressTimer(self):
		curr_pos = self.start_curr + self.getPosition()
		self.current_time_manual += 1
		if curr_pos >= self.end_orig:
			self.doEofCatchup(True)
		p = curr_pos - self.start_orig
		if not self.skip_progress_update:
			self.setProgress(p)

	def getPosition(self):
		if self.catchup_ref_type == 1:
			return self.current_time_manual
		elif HISILICON_4097 and self.catchup_ref_type == 4097:
			return self.current_time_manual
		seekable = self.getSeek()
		if seekable is not None:
			pos = seekable.getPlayPosition()
			if not pos[0]:
				return pos[1] // 90000
		return 0

	def playLastCB(self, answer):
		self.resume_point = self.getResumePoint()
		if answer is True and self.resume_point:
			self.isSeeking = True
			self.seekTo_pos = self.resume_point
			self.doSeekRelative(self.seekTo_pos)

	def getResumePoint(self):
		key = self.orig_sref + "|st=" + str(self.start_orig)
		if key in resumePointCache:
			entry = resumePointCache[key]
			entry[0] = int(time())  # update LRU timestamp
			return entry[1]

	def delResumePoint(self):
		key = self.orig_sref + "|st=" + str(self.start_orig)
		if key in resumePointCache:
			del resumePointCache[key]
			saveResumePoints()

	def __evServiceStart(self):
		if not self.execing:
			return
		self.allow_eof = False
		if self.eof_timer:
			self.eof_timer.start(config.plugins.m3uiptv.catchup_eof_timeout.value * 1000, True)
		self.current_time_manual = 0
		if self.progress_timer:
			self.progress_timer.start(self.progress_change_interval)
		self.start_curr = self.start_orig + self.seekTo_pos
		self.seekTo_pos = 0
		self.invoked_seek_stime = -1
		self.onProgressTimer()
		if not self.isSeeking:
			print("[CATCHUP PLAYER] Checking for resume point...")
			self.resume_point = self.getResumePoint()
			if self.resume_point is not None:
				print("[CATCHUP PLAYER] Found resume point at %d seconds, asking user if they want to resume..." % self.resume_point)
				x = self.resume_point
				Notifications.AddNotificationWithCallback(self.playLastCB, MessageBox, _("Do you want to resume playback?") + "\n" + (_("Resume position at %s") % ("%d:%02d:%02d" % (x / 3600, x % 3600 / 60, x % 60))), timeout=30, default="yes" in config.usage.on_movie_start.value)
		self.isSeeking = False

	def __evServiceEnd(self):
		if self.progress_timer:
			self.progress_timer.stop()

	def __playStateChanged(self, state):
		playstateString = state[3]
		if playstateString == '>':
			self.progress_timer.start(self.progress_change_interval)
		elif playstateString == '||':
			self.progress_timer.stop()
		elif playstateString == 'END':
			self.progress_timer.stop()

	def __seekableStatusChanged(self):
		self["SeekActions"].setEnabled(True)
		for c in self.onPlayStateChanged:
			c(self.seekstate)

	def destroy(self):
		if self.progress_timer:
			self.progress_timer.stop()
			self.progress_timer.callback.remove(self.onProgressTimer)
		if self.seek_timer:
			self.seek_timer.callback.remove(self.onSeekRequest)

	def handleLeave(self, what):
		self.selected_subtitle = None
		real_lastservice = self.lastservice
		self.lastservice = None
		self.servicelist = None
		MoviePlayer.handleLeave(self, what)
		ServiceRestorer(self.session, real_lastservice)

	def leavePlayer(self):
		self.setResumePoint()
		if self.progress_timer:
			self.progress_timer.stop()
			self.progress_timer.callback.remove(self.onProgressTimer)
		self.handleLeave("quit")

	def leavePlayerOnExit(self):
		if self.shown:
			self.hide()
		else:
			self.leavePlayer()

	def doSeekRelative(self, pts):
		self.progress_timer.stop()

		prevstate = self.seekstate
		if self.seekstate == self.SEEK_STATE_EOF:
			if prevstate == self.SEEK_STATE_PAUSE:
				self.setSeekState(self.SEEK_STATE_PAUSE)
			else:
				self.setSeekState(self.SEEK_STATE_PLAY)

		new_start = self.start_orig + pts

		# if pts >= self.duration:
		# 	self.doEofCatchup(True)

		if pts == 0:
			self.duration_curr = self.duration
		else:
			self.duration_curr = self.duration - pts
		sref_split = self.sref_ret.split(":")
		sref_ret = sref_split[10:][0]
		newPlayref = constructCompleteCatchupSref(self.catchup_ref_type, self.orig_sref, sref_ret, new_start, new_start + self.duration_curr, self.duration_curr)
		newPlayref.setName(self.event.getEventName())
		self.session.nav.playService(newPlayref, forceRestart=True)
		self.onProgressTimer()

	def setResumePoint(self):
		service = self.session.nav.getCurrentService()
		print("[CATCHUP PLAYER] Setting resume point...")
		if (service is not None):
			curr_pos = self.start_curr + self.getPosition()
			print("[CATCHUP PLAYER]  Setting resume point... Current position is %d seconds" % curr_pos)
			pos = curr_pos - self.start_orig
			key = self.orig_sref + "|st=" + str(self.start_orig)
			lru = int(time())
			sl = self.duration
			resumePointCache[key] = [lru, pos, sl]
			saveResumePoints()

	def doEofCatchup(self, playing):
		if not self.execing:
			return
		if not playing:
			return
		if self.progress_timer:
			self.progress_timer.stop()
			self.progress_timer.callback.remove(self.onProgressTimer)
		self.delResumePoint()
		self.handleLeave("quit")

	def doEofInternal(self, playing):
		if self.catchup_ref_type == 1 and not self.allow_eof:
			return
		self.doEofCatchup(playing)

	def up(self):
		self.current_seek_step += 600
		self.invokeSeek()

	def down(self):
		self.current_seek_step += -600
		self.invokeSeek()

	def seekBack(self):
		self.invokeSeek(-1)

	def seekFwd(self):
		self.invokeSeek(1)

	def numberSeek(self, key):
		if not self.getPosition():  # most likely "seekable" is currently None, so skip this key press
			return
		self.current_seek_step_multiplier = 1
		self.current_seek_step += {1: - config.seek.selfdefined_13.value, 3: config.seek.selfdefined_13.value, 4: - config.seek.selfdefined_46.value, 6: config.seek.selfdefined_46.value, 7: - config.seek.selfdefined_79.value, 9: config.seek.selfdefined_79.value}[key]
		self.invokeSeek()

	def seekFwdSeekbar(self):
		seek = self.session.openWithCallback(boundFunction(self.SeekTo, 1), MinuteInput)
		seek.title = _("Seek forwards")

	def seekBackSeekbar(self):
		seek = self.session.openWithCallback(boundFunction(self.SeekTo, -1), MinuteInput)
		seek.title = _("Seek back")

	def SeekTo(self, direction, minutes):
		if minutes:
			self.current_seek_step_multiplier = 1
			self.current_seek_step = minutes * 60 * direction
			self.invokeSeek()

	def createSummary(self):
		return CatchupPlayerSummary


class CatchupPlayerSummary(ScreenSummary):
	skin = """
	<screen position="0,0" size="800,480" resolution="800,480">
		<widget source="session.CurrentService" render="Label" position="40,90" size="720,260" font="Regular;75" halign="center" valign="center" zPosition="2">
			<convert type="ServiceName">Name</convert>
		</widget>
		<widget source="parent.progress_summary" render="Progress" position="40,340" size="720,30" borderColor="white" borderWidth="2" zPosition="2"/>
		<widget source="parent.time_elapsed_summary" render="Label" position="40,385" size="320,70" font="Regular;60" halign="left" valign="center"/>
		<widget source="parent.time_remaining_summary" render="Label" position="440,385" size="320,70" font="Regular;60" halign="right" valign="center"/>
		<widget source="global.CurrentTime" render="Label" position="540,10" size="220,84" font="Regular;84" halign="left">
			<convert type="ClockToText">Default</convert>
		</widget>
	</screen>"""

	def __init__(self, session, parent):
		ScreenSummary.__init__(self, session, parent=parent)
		self.skinName = "CatchupPlayerSummary"


def playArchiveEntry(self):
	now = time()
	event, service = self["list"].getCurrent()[:2]
	playref, old_ref, is_dynamic, catchup_ref_type = processIPTVService(service, None, event)
	sref = playref.toString()
	if event is not None:
		stime = event.getBeginTime()
		if "catchupdays=" in service.toString() and stime < now:
			match = re.search(r"catchupdays=(\d*)", service.toString())
			catchup_days = int(match.group(1))
			if now - stime <= datetime.timedelta(days=catchup_days).total_seconds():
				duration = event.getDuration()
				sref_split = sref.split(":")
				url = sref_split[10:][0]
				playref = constructCompleteCatchupSref(catchup_ref_type, service.toString(), url, stime, stime + duration, duration)
				playref.setName(event.getEventName())
				infobar = InfoBar.instance
				if infobar:
					LastService = self.session.nav.getCurrentServiceReferenceOriginal()
					self.session.open(CatchupPlayer, playref, sref_ret=sref, slist=infobar.servicelist, lastservice=LastService, event=event, orig_url=url, start_orig=stime, end_org=stime + duration, duration=duration, catchup_ref_type=catchup_ref_type, orig_sref=service.toString())
