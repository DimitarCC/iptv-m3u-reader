# for localized messages
from . import _

import json
import os
import shutil
from os import makedirs
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from twisted.web import resource, server
from twisted.internet import reactor

from Components.config import config, configfile, ConfigBoolean, ConfigClock, ConfigNumber, ConfigSelection

from .IPTVProviders import providers
from .M3UProvider import M3UProvider
from .XtreemProvider import XtreemProvider
from .StalkerProvider import StalkerProvider
from .TVHeadendProvider import TVHeadendProvider
from .VODProvider import VODProvider
from .WebTexts import webTexts
from .Variables import PROVIDER_FOLDER, USER_IPTV_PROVIDER_SUBSTITUTIONS_FILE, CATCHUP_DEFAULT, CATCHUP_APPEND, CATCHUP_SHIFT, CATCHUP_XTREME, CATCHUP_XTREME_60, CATCHUP_STALKER, CATCHUP_FLUSSONIC, CATCHUP_VOD, PLAYER_5002, USER_AGENTS, USER_AGENT_LIST

PROVIDER_TYPES = ("M3U", "Xtreeme", "Stalker", "TVH", "VOD")

REFRESH_INTERVAL_CHOICES = [-1, 0, 1, 2, 3, 4, 5, 6, 12, 24]
CATCHUP_TYPE_CHOICES =[CATCHUP_DEFAULT, CATCHUP_APPEND, CATCHUP_SHIFT, CATCHUP_XTREME, CATCHUP_XTREME_60, CATCHUP_STALKER, CATCHUP_FLUSSONIC, CATCHUP_VOD]

# provider types that read substitutions.xml at load time (see plugin.readSubstitions())
SUBSTITUTION_CAPABLE_TYPES = ("M3U", "Xtreeme")
# XML element name -> child tags allowed under <substitutions>; catchuptype is only honored for M3U providers
SUBSTITUTION_TYPES = ("servicename", "epgid", "servicetype", "catchuptype")
# valid values for the search-line attribute: the parser does a hard dict lookup by this key
SUBSTITUTION_SEARCH_LINES = ("#EXTINF", "#URL")


def _getWriteProviders():
	# imported lazily to avoid a circular import between plugin.py and this module
	from .plugin import writeProviders
	return writeProviders


def _getReadSubstitions():
	# imported lazily to avoid a circular import between plugin.py and this module
	from .plugin import readSubstitions
	return readSubstitions


def readSubstitutionsRaw(scheme):
	path = USER_IPTV_PROVIDER_SUBSTITUTIONS_FILE % scheme
	result = {t: [] for t in SUBSTITUTION_TYPES}
	if not os.path.exists(path):
		return result
	try:
		root = ET.parse(path).getroot()
	except Exception:
		return result
	for t in SUBSTITUTION_TYPES:
		for type_elem in root.findall(t):
			for subst_elem in type_elem.findall("substitution"):
				content_lines = [line.strip().rstrip(",").strip() for line in (subst_elem.text or "").splitlines()]
				result[t].append({
					"search_line": subst_elem.get("search-line") or "#EXTINF",
					"search_regex": subst_elem.get("search-regex") or "",
					"content": [line for line in content_lines if line],
				})
	return result


def normalizeSubstitutionsPayload(data, ptype):
	cleaned = {t: [] for t in SUBSTITUTION_TYPES}
	for t in SUBSTITUTION_TYPES:
		rules = data.get(t) or []
		if not isinstance(rules, list):
			return None, _("Invalid substitutions data for \"%s\".") % t
		if t == "catchuptype" and ptype != "M3U":
			continue  # catch-up type overrides are only applied for M3U providers
		for rule in rules:
			if not isinstance(rule, dict):
				continue
			search_line = rule.get("search_line") or "#EXTINF"
			if search_line not in SUBSTITUTION_SEARCH_LINES:
				return None, _("Search line must be #EXTINF or #URL.")
			search_regex = str(rule.get("search_regex") or "").strip()
			lines = []
			for raw_line in str(rule.get("content") or "").splitlines():
				line = raw_line.strip().rstrip(",").strip()
				if not line:
					continue
				if line.count(":") != 1:
					return None, _("Each substitution line must be in the form key:value (offending line: \"%s\").") % line
				lines.append(line)
			if not lines:
				continue  # drop empty rules
			if ptype == "M3U" and not search_regex:
				return None, _("Search regex is required for M3U provider substitutions.")
			cleaned[t].append({
				"search_line": search_line,
				"search_regex": search_regex if ptype == "M3U" else "",
				"content": lines,
			})
	return cleaned, None


def writeSubstitutionsRaw(scheme, cleaned):
	path = USER_IPTV_PROVIDER_SUBSTITUTIONS_FILE % scheme
	if not any(cleaned[t] for t in SUBSTITUTION_TYPES):
		try:
			os.remove(path)
		except OSError:
			pass
		return
	makedirs(PROVIDER_FOLDER % scheme, exist_ok=True)
	parts = ["<substitutions>"]
	for t in SUBSTITUTION_TYPES:
		rules = cleaned[t]
		if not rules:
			continue
		parts.append("\t<%s>" % t)
		for rule in rules:
			search_line = escape(rule["search_line"], {'"': "&quot;"})
			search_regex = escape(rule["search_regex"], {'"': "&quot;"})
			body = "\n".join("\t\t\t%s," % line for line in rule["content"]).replace("]]>", "]]]]><![CDATA[>")
			parts.append('\t\t<substitution search-line="%s" search-regex="%s">' % (search_line, search_regex))
			parts.append("<![CDATA[")
			parts.append(body)
			parts.append("]]>")
			parts.append("\t\t</substitution>")
		parts.append("\t</%s>" % t)
	parts.append("</substitutions>")
	with open(path, "w", encoding="utf-8") as fd:
		fd.write("\n".join(parts))


def providerToDict(providerObj):
	return {
		"scheme": providerObj.scheme,
		"type": providerObj.type,
		"iptv_service_provider": providerObj.iptv_service_provider,
		"url": providerObj.url,
		"playlist_type": getattr(providerObj, "playlist_type", "m3u"),
		"refresh_interval": providerObj.refresh_interval,
		"static_urls": providerObj.static_urls,
		"search_criteria": providerObj.search_criteria,
		"ignore_vod": providerObj.ignore_vod,
		"create_epg": providerObj.create_epg,
		"epg_url": providerObj.epg_url,
		"is_custom_xmltv": providerObj.is_custom_xmltv,
		"custom_xmltv_url": providerObj.custom_xmltv_url,
		"epg_match_strategy": providerObj.epg_match_strategy,
		"username": providerObj.username,
		"password": providerObj.password,
		"mac": providerObj.mac,
		"custom_serial": getattr(providerObj, "custom_serial", ""),
		"custom_device_id1": getattr(providerObj, "custom_device_id1", ""),
		"custom_device_id2": getattr(providerObj, "custom_device_id2", ""),
		"custom_signature": getattr(providerObj, "custom_signature", ""),
		"epg_time_offset": getattr(providerObj, "epg_time_offset", 0),
		"play_system": providerObj.play_system,
		"play_system_catchup": providerObj.play_system_catchup,
		"output_format": providerObj.output_format,
		"catchup_type": providerObj.catchup_type,
		"picons": providerObj.picons,
		"picon_gen_strategy": providerObj.picon_gen_strategy,
		"picon_threads": providerObj.picon_threads,
		"create_bouquets_strategy": providerObj.create_bouquets_strategy,
		"use_provider_tsid": providerObj.use_provider_tsid,
		"user_provider_ch_num": providerObj.user_provider_ch_num,
		"provider_tsid_search_criteria": providerObj.provider_tsid_search_criteria,
		"ch_order_strategy": providerObj.ch_order_strategy,
		"custom_user_agent": providerObj.custom_user_agent,
		"auto_updates": providerObj.auto_updates,
		"has_media_library": providerObj.has_media_library,
		"media_library_type": providerObj.media_library_type,
		"media_library_url": providerObj.media_library_url,
		"media_library_username": providerObj.media_library_username,
		"media_library_password": providerObj.media_library_password,
		"media_library_token": providerObj.media_library_token,
		# state, read only
		"updating": providerObj.updating,
		"progress": providerObj.progress_percentage,
		"update_result": getattr(providerObj, "web_update_result", ""),
	}


def webBouquetCreated(providerObj, error):
	providerObj.web_update_result = "failed" if error else "ok"


def generateBouquets(providerObj):
	# returns False when an update of this provider is already running
	if providerObj.updating:
		return False
	providerObj.web_update_result = ""
	providerObj.progress_percentage = -1
	if webBouquetCreated not in providerObj.onBouquetCreated:
		providerObj.onBouquetCreated.append(webBouquetCreated)

	def finished(result):
		if not providerObj.web_update_result:  # not every provider type reports through onBouquetCreated
			providerObj.web_update_result = "ok"

	def failed(failure):
		print("[M3UIPTV][WebManager] Error during bouquet creation:", failure.getTraceback())
		providerObj.web_update_result = "failed"

	providerObj.updateBouquets().addCallbacks(finished, failed)
	return True


def newProviderForType(ptype, existing=None):
	cls = {"M3U": M3UProvider, "Xtreeme": XtreemProvider, "Stalker": StalkerProvider, "TVH": TVHeadendProvider, "VOD": VODProvider}[ptype]
	if existing is not None and isinstance(existing, cls):
		return existing
	return cls()


def applyProviderData(providerObj, data, is_edit):
	ptype = providerObj.type
	providerObj.iptv_service_provider = data.get("iptv_service_provider", "").strip()
	providerObj.url = data.get("url", "").strip()
	providerObj.ignore_vod = bool(data.get("ignore_vod", providerObj.ignore_vod))
	providerObj.auto_updates = bool(data.get("auto_updates", providerObj.auto_updates))

	if ptype != "VOD":
		providerObj.play_system = str(data.get("play_system", providerObj.play_system))
		providerObj.play_system_catchup = str(data.get("play_system_catchup", providerObj.play_system_catchup))
		providerObj.create_epg = bool(data.get("create_epg", providerObj.create_epg))
		providerObj.picons = bool(data.get("picons", providerObj.picons))
		providerObj.picon_gen_strategy = int(data.get("picon_gen_strategy", providerObj.picon_gen_strategy))
		providerObj.picon_threads = int(data.get("picon_threads", providerObj.picon_threads))
		providerObj.create_bouquets_strategy = int(data.get("create_bouquets_strategy", providerObj.create_bouquets_strategy))
		providerObj.use_provider_tsid = bool(data.get("use_provider_tsid", providerObj.use_provider_tsid))
		providerObj.user_provider_ch_num = bool(data.get("user_provider_ch_num", providerObj.user_provider_ch_num))
		providerObj.provider_tsid_search_criteria = data.get("provider_tsid_search_criteria", providerObj.provider_tsid_search_criteria)
		custom_user_agent = data.get("custom_user_agent", providerObj.custom_user_agent)
		if custom_user_agent == "off" or custom_user_agent in USER_AGENTS:  # an unknown key would break bouquet generation
			providerObj.custom_user_agent = custom_user_agent
		providerObj.ch_order_strategy = int(data.get("ch_order_strategy", providerObj.ch_order_strategy))

		if ptype in ("Xtreeme", "M3U"):
			providerObj.catchup_type = int(data.get("catchup_type", providerObj.catchup_type))
			if ptype == "Xtreeme" and providerObj.catchup_type not in (CATCHUP_XTREME, CATCHUP_XTREME_60):  # the on-box editor only offers these for Xtream Codes
				providerObj.catchup_type = CATCHUP_XTREME

		if ptype == "M3U":
			providerObj.refresh_interval = int(data.get("refresh_interval", providerObj.refresh_interval))
			if providerObj.refresh_interval not in REFRESH_INTERVAL_CHOICES:  # must match the on-box editor choices
				providerObj.refresh_interval = min((x for x in REFRESH_INTERVAL_CHOICES if x > 0), key=lambda x: abs(x - providerObj.refresh_interval))
			providerObj.static_urls = bool(data.get("static_urls", providerObj.static_urls))
			providerObj.search_criteria = data.get("search_criteria") or ""
			providerObj.epg_url = data.get("epg_url", providerObj.epg_url)
			providerObj.is_custom_xmltv = bool(data.get("is_custom_xmltv", providerObj.is_custom_xmltv))
			providerObj.custom_xmltv_url = data.get("custom_xmltv_url", providerObj.custom_xmltv_url)
			providerObj.epg_match_strategy = int(data.get("epg_match_strategy", providerObj.epg_match_strategy))
			providerObj.has_media_library = bool(data.get("has_media_library", providerObj.has_media_library))
			providerObj.media_library_type = data.get("media_library_type", providerObj.media_library_type)
			providerObj.media_library_url = data.get("media_library_url", providerObj.media_library_url)
			providerObj.media_library_username = data.get("media_library_username", providerObj.media_library_username)
			providerObj.media_library_password = data.get("media_library_password", providerObj.media_library_password)
			providerObj.media_library_token = data.get("media_library_token", providerObj.media_library_token)
		elif ptype in ("Xtreeme", "TVH"):
			providerObj.username = data.get("username", providerObj.username)
			providerObj.password = data.get("password", providerObj.password)
			providerObj.is_custom_xmltv = bool(data.get("is_custom_xmltv", providerObj.is_custom_xmltv))
			providerObj.custom_xmltv_url = data.get("custom_xmltv_url", providerObj.custom_xmltv_url)
			if ptype == "Xtreeme":
				providerObj.output_format = data.get("output_format", providerObj.output_format)
		elif ptype == "Stalker":
			new_mac = data.get("mac", providerObj.mac)
			new_serial = data.get("custom_serial", providerObj.custom_serial)
			new_devid1 = data.get("custom_device_id1", providerObj.custom_device_id1)
			new_devid2 = data.get("custom_device_id2", providerObj.custom_device_id2)
			new_signature = data.get("custom_signature", providerObj.custom_signature)
			if new_mac != providerObj.mac:
				providerObj.serial = ""
				providerObj.devid = ""
				providerObj.devid2 = ""
				providerObj.signature = ""
			if new_serial != providerObj.custom_serial:
				providerObj.serial = ""
			if new_devid1 != providerObj.custom_device_id1:
				providerObj.devid = ""
			if new_devid2 != providerObj.custom_device_id2:
				providerObj.devid2 = ""
			if new_signature != providerObj.custom_signature or new_serial != providerObj.custom_serial or new_devid1 != providerObj.custom_device_id1 or new_devid2 != providerObj.custom_device_id2:
				providerObj.signature = ""
			providerObj.mac = new_mac
			providerObj.custom_serial = new_serial
			providerObj.custom_device_id1 = new_devid1
			providerObj.custom_device_id2 = new_devid2
			providerObj.custom_signature = new_signature
			providerObj.output_format = data.get("output_format", providerObj.output_format)
			providerObj.epg_time_offset = int(data.get("epg_time_offset", providerObj.epg_time_offset))
	else:
		providerObj.playlist_type = data.get("playlist_type", providerObj.playlist_type)

	if getattr(providerObj, "onid", None) is None:
		used = {x.onid for x in providers.values() if hasattr(x, "onid")}
		providerObj.onid = min(set(range(1, len(used) + 2)) - used)

	return providerObj


def validateProviderData(ptype, data, scheme, is_edit):
	if ptype not in PROVIDER_TYPES:
		return _("Invalid provider type.")
	if not data.get("iptv_service_provider", "").strip():
		return _("Provider name must be filled in.")
	if not data.get("url", "").strip():
		return _("URL must be filled in.")
	if not scheme:
		return _("Scheme must be filled in.")
	if not is_edit and scheme in providers:
		return _("Scheme must be unique. \"%s\" is already in use. Please update this field.") % scheme
	if ptype == "Xtreeme" and (not data.get("username", "").strip() or not data.get("password", "")):
		return _("Username and password must be filled in for Xtream Codes providers.")
	if ptype == "Stalker" and not data.get("mac", "").strip():
		return _("MAC address must be filled in for Stalker providers.")
	return None


# No login of its own: the resources are only served through OpenWebif, which checks access according to its settings
# for every page below its root.


class JsonResource(resource.Resource):
	def jsonResponse(self, request, obj, code=200):
		request.setResponseCode(code)
		request.setHeader(b"Content-Type", b"application/json; charset=utf-8")
		return json.dumps(obj).encode("utf-8")

	def readJsonBody(self, request):
		try:
			raw = request.content.read()
			return json.loads(raw.decode("utf-8")) if raw else {}
		except Exception:
			return None

class ProviderItemResource(JsonResource):
	isLeaf = True

	def __init__(self, scheme):
		JsonResource.__init__(self)
		self.scheme = scheme

	def render_GET(self, request):
		providerObj = providers.get(self.scheme)
		if providerObj is None:
			return self.jsonResponse(request, {"error": _("Provider not found.")}, 404)
		return self.jsonResponse(request, providerToDict(providerObj))

	def render_PUT(self, request):
		providerObj = providers.get(self.scheme)
		if providerObj is None:
			return self.jsonResponse(request, {"error": _("Provider not found.")}, 404)
		data = self.readJsonBody(request)
		if data is None:
			return self.jsonResponse(request, {"error": _("Invalid JSON body.")}, 400)
		ptype = providerObj.type
		error = validateProviderData(ptype, data, self.scheme, True)
		if error:
			return self.jsonResponse(request, {"error": error}, 400)
		providerObj = applyProviderData(providerObj, data, True)
		providers[self.scheme] = providerObj
		_getWriteProviders()()
		return self.jsonResponse(request, providerToDict(providerObj))

	def render_POST(self, request):
		# actions on a provider: api/providers/<scheme>/generate and .../clear
		providerObj = providers.get(self.scheme)
		if providerObj is None:
			return self.jsonResponse(request, {"error": _("Provider not found.")}, 404)
		# other web sites can't send this content type with the browser's saved login without being allowed to
		if not (request.getHeader(b"content-type") or b"").startswith(b"application/json"):
			return self.jsonResponse(request, {"error": _("Invalid JSON body.")}, 400)
		action = request.postpath[0] if request.postpath else b""
		if action not in (b"generate", b"clear"):
			return self.jsonResponse(request, {"error": _("Unknown action")}, 404)
		if providerObj.updating:
			return self.busyResponse(request, providerObj)
		if action == b"generate":
			generateBouquets(providerObj)
			return self.jsonResponse(request, providerToDict(providerObj), 202)
		try:
			providerObj.removeAllData()
		except Exception as err:
			print("[M3UIPTV][WebManager] error while clearing provider data:", err)
			return self.jsonResponse(request, {"error": str(err)}, 500)
		providerObj.web_update_result = ""
		return self.jsonResponse(request, providerToDict(providerObj))

	def busyResponse(self, request, providerObj):
		return self.jsonResponse(request, {"error": _("%s: bouquet creation is already running") % providerObj.iptv_service_provider}, 409)

	def render_DELETE(self, request):
		providerObj = providers.get(self.scheme)
		if providerObj is None:
			return self.jsonResponse(request, {"error": _("Provider not found.")}, 404)
		if providerObj.updating:  # the running update would write the bouquets again
			return self.busyResponse(request, providerObj)
		try:
			providerObj.removeBouquets()
			providerObj.removeVoDData()
			providerObj.removeEpgSources()
			providerObj.removePicons()
		except Exception as err:
			print("[M3UIPTV][WebManager] error during provider cleanup on delete:", err)
		del providers[self.scheme]
		_getWriteProviders()()
		shutil.rmtree(PROVIDER_FOLDER % self.scheme, True)
		return self.jsonResponse(request, {"ok": True})


class ProvidersResource(JsonResource):
	def getChild(self, name, request):
		scheme = name.decode("utf-8") if isinstance(name, bytes) else name
		if not scheme:
			return self
		return ProviderItemResource(scheme)

	def render_GET(self, request):
		result = [providerToDict(providers[scheme]) for scheme in sorted(providers, key=lambda s: providers[s].iptv_service_provider.lower())]
		return self.jsonResponse(request, result)

	def render_POST(self, request):
		data = self.readJsonBody(request)
		if data is None:
			return self.jsonResponse(request, {"error": _("Invalid JSON body.")}, 400)
		ptype = data.get("type", "M3U")
		scheme = M3UProvider().cleanFilename(data.get("scheme", "").strip())
		error = validateProviderData(ptype, data, scheme, False)
		if error:
			return self.jsonResponse(request, {"error": error}, 400)
		providerObj = newProviderForType(ptype)
		providerObj.scheme = scheme
		providerObj = applyProviderData(providerObj, data, False)
		makedirs(PROVIDER_FOLDER % scheme, exist_ok=True)
		providers[scheme] = providerObj
		_getWriteProviders()()
		return self.jsonResponse(request, providerToDict(providerObj), 201)


class SubstitutionItemResource(JsonResource):
	isLeaf = True

	def __init__(self, scheme):
		JsonResource.__init__(self)
		self.scheme = scheme

	def render_GET(self, request):
		if self.scheme not in providers:
			return self.jsonResponse(request, {"error": _("Provider not found.")}, 404)
		return self.jsonResponse(request, readSubstitutionsRaw(self.scheme))

	def render_PUT(self, request):
		providerObj = providers.get(self.scheme)
		if providerObj is None:
			return self.jsonResponse(request, {"error": _("Provider not found.")}, 404)
		if providerObj.type not in SUBSTITUTION_CAPABLE_TYPES:
			return self.jsonResponse(request, {"error": _("Substitutions are only supported for M3U and Xtream Codes providers.")}, 400)
		data = self.readJsonBody(request)
		if not isinstance(data, dict):
			return self.jsonResponse(request, {"error": _("Invalid JSON body.")}, 400)
		cleaned, error = normalizeSubstitutionsPayload(data, providerObj.type)
		if error:
			return self.jsonResponse(request, {"error": error}, 400)
		writeSubstitutionsRaw(self.scheme, cleaned)
		providerObj.servicename_substitutions, providerObj.epg_substitions, providerObj.servicetype_substitions, providerObj.catchuptype_substitions = _getReadSubstitions()(self.scheme)
		return self.jsonResponse(request, cleaned)


class SubstitutionsResource(JsonResource):
	def getChild(self, name, request):
		scheme = name.decode("utf-8") if isinstance(name, bytes) else name
		if not scheme:
			return self
		return SubstitutionItemResource(scheme)

	def render_GET(self, request):
		return self.jsonResponse(request, {"error": _("Scheme not specified.")}, 400)


class MetaResource(JsonResource):
	isLeaf = True

	def render_GET(self, request):
		return self.jsonResponse(request, {
			"provider_types": PROVIDER_TYPES,
			"catchup_types": CATCHUP_TYPE_CHOICES,
		})


def generalSettings():
	# The plugin's settings which can be edited here, as (section, [(key, config element, label, help, needs a restart)]).
	# Labels and help texts are those of the settings screen. "Enable IPTV manager" and "Enable Playlist manager web
	# interface" are only on the box, as switching them off would remove this page.
	plugin = config.plugins.m3uiptv
	general = [
		("check_internet", plugin.check_internet, _("Check for Network"), _("Do a check is network available before try to retrieve the iptv playlist. If no network try backup services."), False),
		("req_timeout", plugin.req_timeout, _("Request timeout"), _("Timeout in seconds for the requests of getting playlist."), False),
		("picon_threads", plugin.picon_threads, _("Picon max threads"), _("Maximum number of threads during picon downloads. If the box returns errors or fails to download some picons, set a lower number."), False),
		("inmenu", plugin.inmenu, _("Show 'Video on Demand' menu entry"), _("Allow showing of 'Video on Demand' menu entry in Main Menu."), True),
		("inextensions", plugin.inextensions, _("Show 'Video on Demand' extensions entry"), _("Allow showing of 'Video on Demand' entry in the extensions (BLUE button) menu."), True),
		("bouquet_names_case", plugin.bouquet_names_case, _("Bouquet name character case"), _("Specify the character case used for bouquet names and titles."), False),
		("vod_play_system", plugin.vod_play_system, _("VoD playback system"), _("Specify the type of services that will be generated for VoD items."), False),
		("display_poster", plugin.display_poster, _("Download and display posters for VoD items"), _("Download and display posters for VoD items if available."), False),
	]
	if hasattr(config.usage, "http_buffersize"):
		general.append(("http_buffersize", config.usage.http_buffersize, _("Size of buffer for http streaming"), _("Configure the buffer size for http streaming. A larger buffer can help with stuttering when the network connection is not stable, but also increases the delay between the stream and live TV."), False))
	if len(plugin.fallback_picon_loc.choices) > 1:
		general.append(("fallback_picon_loc", plugin.fallback_picon_loc, _("Fallback location for picons"), _("Fallback location for picons used when current active picon location can not be detected."), False))

	downloads = [
		("download_location", plugin.download_location, _("Download location"), _("Where downloaded VoD items and catchup events are saved."), False),
		("download_folder", plugin.download_folder, _("Download folder"), "", False),
		("download_margin_before", plugin.download_margin_before, _("Catchup download margin before event"), _("Also download this much before the event starts, in case the EPG times are not exact."), False),
		("download_margin_after", plugin.download_margin_after, _("Catchup download margin after event"), _("Also download this much after the event ends, in case the EPG times are not exact."), False),
		("download_quality", plugin.download_quality, _("Download quality"), _("Which quality to download when a stream offers several (HLS only)."), False),
		("download_notify", plugin.download_notify, _("Show message when a download finishes"), _("Show a message when a download has finished. Failed downloads are always reported."), False),
	]

	catchup = [
		("catchup_eof_timeout", plugin.catchup_eof_timeout, _("Catchup/Archive EOF timeout"), _("Timeout in seconds for the catchup/archive playback eof timeout to be delayed."), False),
		("epg_loc_port", plugin.epg_loc_port, _("Local EPG server listening port"), _("A local port for the EPG server. Mainly used for Stalker portals due to lack of persistent EPG."), True),
	]
	if hasattr(config.epg, "histminutes"):
		catchup.insert(0, ("histminutes", config.epg.histminutes, _("Enable catchup/archive entries in EPG screens for period"), _("Enables possibility to return back in epg screens so to use old entries for invoke catchup/archive/timeshift."), False))

	days = (_("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday"), _("Sunday"))
	schedule = [
		("schedule", plugin.schedule, _("Schedule update"), _("Select 'yes' for automated updates of providers.") + " " + _("Also requires enabling in each individual provider that is to be updated."), False),
		("scheduletime", plugin.scheduletime, _("Schedule time of day"), _("Set the time of day to perform the update."), False),
	] + [("day%d" % i, plugin.days[i], days[i], "", False) for i in range(7)]

	return [(_("General"), general), (_("Downloads"), downloads), (_("Catchup and EPG"), catchup), (_("Scheduled updates"), schedule)]


def settingToDict(key, element, label, help, restart):
	item = {"key": key, "label": label, "help": help, "restart": restart, "value": element.value}
	if isinstance(element, ConfigBoolean):
		item["type"] = "bool"
	elif isinstance(element, ConfigClock):
		item["type"] = "time"
		item["value"] = "%02d:%02d" % tuple(element.value)
	elif isinstance(element, ConfigSelection):  # includes ConfigSelectionNumber
		item["type"] = "select"
		item["value"] = str(element.value)
		item["choices"] = [[str(choice), str(element.toDisplayString(choice))] for choice in element.choices]
	elif isinstance(element, ConfigNumber):
		item["type"] = "number"
	else:
		item["type"] = "text"
	return item


def parseSetting(element, value):
	# converts a value received from the web page, raising ValueError when it isn't valid for the config element
	if isinstance(element, ConfigBoolean):
		if isinstance(value, bool):
			return value
	elif isinstance(element, ConfigClock):
		hours, minutes = (int(x) for x in str(value).split(":"))
		if 0 <= hours <= 23 and 0 <= minutes <= 59:
			return [hours, minutes]
	elif isinstance(element, ConfigSelection):
		for choice in element.choices:
			if str(choice) == str(value):
				return choice
	elif isinstance(element, ConfigNumber):
		if 1 <= int(value) <= 65535:  # the only number is a port
			return int(value)
	elif isinstance(value, str) and value.strip():
		return value.strip()
	raise ValueError


class SettingsResource(JsonResource):
	isLeaf = True

	def render_GET(self, request):
		return self.jsonResponse(request, [{"title": title, "items": [settingToDict(*x) for x in items]} for title, items in generalSettings()])

	def render_PUT(self, request):
		data = self.readJsonBody(request)
		if not isinstance(data, dict):
			return self.jsonResponse(request, {"error": _("Invalid JSON body.")}, 400)
		elements = {}
		values = {}
		for title, items in generalSettings():
			for key, element, label, help, restart in items:
				elements[key] = element
				if key in data:
					try:
						values[key] = parseSetting(element, data[key])
					except (ValueError, TypeError):
						return self.jsonResponse(request, {"error": _("Invalid value for: %s") % label}, 400)

		def newValue(key):
			return values.get(key, elements[key].value)

		if not any(newValue("day%d" % i) for i in range(7)):
			return self.jsonResponse(request, {"error": _("At least one day of the week must be selected")}, 400)
		folder = newValue("download_folder")
		if newValue("download_location") == "custom" and not (os.path.isabs(folder) and os.path.isdir(folder)):
			return self.jsonResponse(request, {"error": _("The download folder %s is not available.") % folder}, 400)

		for key, value in values.items():
			elements[key].value = value
		reschedule = any(elements[key].isChanged() for key in elements if key.startswith(("schedule", "day")))
		for key in values:
			elements[key].save()
		configfile.save()
		if reschedule:
			from . import plugin
			if plugin.autoScheduleTimer is not None:
				plugin.autoScheduleTimer.setSchedule()
		return self.render_GET(request)


class IndexResource(resource.Resource):
	isLeaf = True

	def render_GET(self, request):
		request.setHeader(b"Content-Type", b"text/html; charset=utf-8")
		user_agent_options = "".join('<option value="%s">%s</option>' % (escape(key), escape(name)) for key, name, user_agent in USER_AGENT_LIST)
		# "<" is escaped so that no translation can end the script element
		texts = json.dumps(webTexts()).replace("<", "\\u003c")[1:-1]
		page = WEB_UI_HTML.replace("Exteplayer3", PLAYER_5002).replace("<!--USER_AGENT_OPTIONS-->", user_agent_options)
		return page.replace("/*TEXTS*/", texts).encode("utf-8")


class WebManagerRoot(resource.Resource):
	# mounted under /m3uiptv in OpenWebif
	def __init__(self):
		resource.Resource.__init__(self)
		self.putChild(b"", IndexResource())
		api = resource.Resource()
		api.putChild(b"providers", ProvidersResource())
		api.putChild(b"substitutions", SubstitutionsResource())
		api.putChild(b"meta", MetaResource())
		api.putChild(b"settings", SettingsResource())
		self.putChild(b"api", api)

	def render(self, request):
		# the UI uses relative API paths so it needs the trailing slash
		if request.path.rstrip(b"/") == request.path:
			request.redirect(request.path + b"/")
			return b""
		return resource.Resource.render(self, request)


_webif_mounted = False
WEBIF_MOUNT_NAME = b"m3uiptv"


def _findWebifRoot():
	# e2reactor can't list its listeners, so look for OpenWebif's twisted Site among the live objects
	import gc
	for obj in gc.get_objects():
		try:
			if not isinstance(obj, server.Site):
				continue
			res = obj.resource
		except Exception:
			continue
		if res is None or "OpenWebif" not in type(res).__module__ and "OpenWebif" not in type(getattr(res, "resource", None)).__module__:
			continue
		# OpenWebif wraps its RootController in an AuthResource that forwards all lookups to .resource
		while hasattr(res, "resource") and hasattr(res.resource, "putChild"):
			res = res.resource
		if hasattr(res, "putChild"):
			return res
	return None


def attachToWebif(retries=10):
	global _webif_mounted
	if _webif_mounted:
		return
	try:
		root = _findWebifRoot()
	except Exception as err:
		print("[M3UIPTV][WebManager] OpenWebif lookup failed:", err)
		root = None
	if root is None:
		if retries > 0:
			reactor.callLater(5, attachToWebif, retries - 1)
		else:
			print("[M3UIPTV][WebManager] OpenWebif not found, not mounted")
		return
	try:
		root.putChild(WEBIF_MOUNT_NAME, WebManagerRoot())
		_webif_mounted = True
		print("[M3UIPTV][WebManager] mounted in OpenWebif at /m3uiptv/")
	except Exception as err:
		print("[M3UIPTV][WebManager] failed to mount in OpenWebif:", err)


def startWebManager():
	attachToWebif()


WEB_UI_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>M3UIPTV Playlist Manager</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root {
    color-scheme: light dark;
    --bg: #f2f2f2;
    --text: #222;
    --text-muted: #777;
    --header-bg: #1d3557;
    --header-text: #fff;
    --surface: #fff;
    --surface-alt: #f7f7f7;
    --surface-hover: #fafafa;
    --border: #e0e0e0;
    --input-border: #ccc;
    --input-bg: #fff;
    --shadow: rgba(0,0,0,.15);
    --backdrop: rgba(0,0,0,.5);
    --accent: #1d3557;
    --accent-text: #fff;
    --danger: #c0392b;
    --danger-text: #fff;
    --secondary-bg: #ddd;
    --secondary-text: #222;
    --badge-bg: #e0e6f0;
    --badge-text: #1d3557;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #16181d;
      --text: #e6e6e6;
      --text-muted: #9a9a9a;
      --header-bg: #12233f;
      --header-text: #fff;
      --surface: #22252c;
      --surface-alt: #2a2d35;
      --surface-hover: #2f333c;
      --border: #383c46;
      --input-border: #4a4e59;
      --input-bg: #1b1e24;
      --shadow: rgba(0,0,0,.4);
      --backdrop: rgba(0,0,0,.65);
      --accent: #3a6ea5;
      --accent-text: #fff;
      --danger: #e0574a;
      --danger-text: #fff;
      --secondary-bg: #3a3e47;
      --secondary-text: #e6e6e6;
      --badge-bg: #2c3a52;
      --badge-text: #a9c5eb;
    }
  }
  body { font-family: sans-serif; margin: 0; padding: 0; background: var(--bg); color: var(--text); }
  header { background: var(--header-bg); color: var(--header-text); padding: 16px 24px; }
  header h1 { margin: 0; font-size: 20px; }
  main { max-width: 960px; margin: 24px auto; padding: 0 16px; }
  table { width: 100%; border-collapse: collapse; background: var(--surface); box-shadow: 0 1px 3px var(--shadow); }
  th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); font-size: 14px; }
  th { background: var(--surface-alt); }
  tr:hover td { background: var(--surface-hover); }
  .actions { white-space: nowrap; width: 1%; }
  .actions button { margin-right: 4px; padding: 6px; line-height: 0; vertical-align: middle; }
  .actions button:last-child { margin-right: 0; }
  .actions button:disabled { opacity: 0.4; cursor: default; }
  .actions svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .status { font-size: 12px; color: var(--text-muted); }
  .status.failed { color: var(--danger); }
  .help { font-size: 12px; color: var(--text-muted); }
  .field input[type=time] { padding: 6px 8px; font-size: 14px; border: 1px solid var(--input-border); border-radius: 4px; background: var(--input-bg); color: var(--text); }
  #settingsFields .field.checkbox { flex-wrap: wrap; }
  #settingsFields .field.checkbox .help { flex-basis: 100%; }
  button { cursor: pointer; border: none; border-radius: 4px; padding: 6px 12px; font-size: 13px; }
  .btn-primary { background: var(--accent); color: var(--accent-text); }
  .btn-danger { background: var(--danger); color: var(--danger-text); }
  .btn-secondary { background: var(--secondary-bg); color: var(--secondary-text); }
  .toolbar { margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; }
  .modal-backdrop { position: fixed; inset: 0; background: var(--backdrop); display: none; align-items: center; justify-content: center; padding: 16px; }
  .modal-backdrop.open { display: flex; }
  .modal { background: var(--surface); border-radius: 6px; width: 100%; max-width: 640px; max-height: 90vh; overflow-y: auto; padding: 20px 24px; }
  .modal h2 { margin-top: 0; }
  .field { margin-bottom: 12px; display: flex; flex-direction: column; gap: 4px; }
  .field label { font-size: 13px; font-weight: 600; }
  .field input[type=text], .field input[type=password], .field input[type=number], .field select, .field textarea {
    padding: 6px 8px; font-size: 14px; border: 1px solid var(--input-border); border-radius: 4px;
    background: var(--input-bg); color: var(--text);
  }
  .field textarea { font-family: monospace; font-size: 13px; resize: vertical; }
  .field.checkbox { flex-direction: row; align-items: center; }
  .field.checkbox label { font-weight: normal; }
  .row { display: flex; gap: 12px; }
  .row .field { flex: 1; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
  .error { color: var(--danger); font-size: 13px; margin-bottom: 8px; }
  .type-badge { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; background: var(--badge-bg); color: var(--badge-text); }
  .empty { padding: 24px; text-align: center; color: var(--text-muted); }
  fieldset { border: 1px solid var(--border); border-radius: 4px; margin: 0 0 12px 0; }
  legend { font-size: 13px; font-weight: 600; padding: 0 6px; }
  .subst-hint { font-size: 12px; color: var(--text-muted); margin: -4px 0 10px 0; }
  .rule-block { border: 1px solid var(--border); border-radius: 4px; padding: 10px; margin-bottom: 10px; }
  .rule-block .modal-actions { margin-top: 8px; }
</style>
</head>
<body>
<header><h1>M3UIPTV &mdash; Playlist Manager</h1></header>
<main>
  <div class="toolbar">
    <div id="count"></div>
    <div>
      <button class="btn-secondary" id="btnSettings">&#9881; <span>Settings</span></button>
      <button class="btn-primary" id="btnAdd">+ <span>Add provider</span></button>
    </div>
  </div>
  <div id="tableWrap">
    <table id="table">
      <thead><tr><th>Name</th><th>Type</th><th>URL</th><th>Scheme</th><th></th></tr></thead>
      <tbody id="tbody"></tbody>
    </table>
  </div>
</main>

<div class="modal-backdrop" id="backdropSettings">
  <div class="modal">
    <h2>Settings</h2>
    <div class="error" id="settingsError" style="display:none"></div>
    <form id="settingsForm">
      <div id="settingsFields"></div>
      <div class="subst-hint">* takes effect after a restart of the receiver's GUI.</div>
      <div class="modal-actions">
        <button type="button" class="btn-secondary" id="btnSettingsCancel">Cancel</button>
        <button type="submit" class="btn-primary">Save</button>
      </div>
    </form>
  </div>
</div>

<div class="modal-backdrop" id="backdrop">
  <div class="modal">
    <h2 id="modalTitle">Add provider</h2>
    <div class="error" id="formError" style="display:none"></div>
    <form id="providerForm">
      <div class="field">
        <label>Provider Type</label>
        <select name="type" id="fType">
          <option value="M3U">M3U/M3U8</option>
          <option value="Xtreeme">Xtream Codes</option>
          <option value="Stalker">Stalker portal</option>
          <option value="TVH">TVHeadend server</option>
          <option value="VOD">Video on Demand</option>
        </select>
      </div>
      <div class="field">
        <label>Provider name</label>
        <input type="text" name="iptv_service_provider" required>
      </div>
      <div class="field">
        <label>URL</label>
        <input type="text" name="url" required>
      </div>
      <div class="field" id="fSchemeWrap">
        <label>Scheme (unique id)</label>
        <input type="text" name="scheme" required>
      </div>

      <fieldset id="fsM3U"><legend>M3U options</legend>
        <div class="field checkbox"><input type="checkbox" name="static_urls" id="staticurl"><label for="staticurl">Use static URLs</label></div>
        <div class="field">
          <label>Refresh interval (hours, -1=off, 0=on)</label>
          <input type="number" name="refresh_interval" value="1">
        </div>
        <div class="field">
          <label>Filter (search criteria)</label>
          <input type="text" name="search_criteria" value='tvg-id="{SID}"'>
        </div>
      </fieldset>

      <fieldset id="fsUserPass"><legend>Authentication</legend>
        <div class="row">
          <div class="field"><label>Username</label><input type="text" name="username"></div>
          <div class="field"><label>Password</label><input type="password" name="password"></div>
        </div>
      </fieldset>

      <fieldset id="fsStalker"><legend>Stalker portal</legend>
        <div class="field"><label>MAC address</label><input type="text" name="mac" placeholder="00:1A:79:XX:XX:XX"></div>
        <div class="row">
          <div class="field"><label>Serial (optional)</label><input type="text" name="custom_serial"></div>
          <div class="field"><label>Device ID 1 (optional)</label><input type="text" name="custom_device_id1"></div>
        </div>
        <div class="row">
          <div class="field"><label>Device ID 2 (optional)</label><input type="text" name="custom_device_id2"></div>
          <div class="field"><label>Signature (optional)</label><input type="text" name="custom_signature"></div>
        </div>
      </fieldset>

      <div class="field checkbox" id="fNoVodWrap"><input type="checkbox" name="ignore_vod" id="novod"><label for="novod">Skip VOD entries</label></div>

      <fieldset id="fsEpg"><legend>EPG</legend>
        <div class="field checkbox"><input type="checkbox" name="create_epg" id="createepg" checked><label for="createepg">Generate EPG files for EPGImport plugin</label></div>
        <div class="field checkbox"><input type="checkbox" name="is_custom_xmltv" id="customxmltv"><label for="customxmltv">Use custom XMLTV URL</label></div>
        <div class="field"><label>Custom XMLTV URL</label><input type="text" name="custom_xmltv_url"></div>
      </fieldset>

      <fieldset id="fsPlayback"><legend>Playback</legend>
        <div class="row">
          <div class="field">
            <label>Playback system</label>
            <select name="play_system">
              <option value="4097">GStreamer / HiSilicon</option>
              <option value="1">DVB</option>
              <option value="5002">Exteplayer3</option>
            </select>
          </div>
          <div class="field">
            <label>Catchup playback system</label>
            <select name="play_system_catchup">
              <option value="4097">GStreamer / HiSilicon</option>
              <option value="1">DVB</option>
              <option value="5002">Exteplayer3</option>
            </select>
          </div>
        </div>
        <div class="field">
          <label>Custom User-Agent</label>
          <select name="custom_user_agent">
            <option value="off">Off</option>
            <!--USER_AGENT_OPTIONS-->
          </select>
        </div>
        <div class="row">
          <div class="field" id="fOutputFormatWrap">
            <label>Stream output format</label>
            <select name="output_format">
              <option value="ts">Transport stream (TS)</option>
              <option value="m3u8">HLS (M3U8)</option>
            </select>
          </div>
          <div class="field" id="fCatchupTypeWrap">
            <label>Catchup type</label>
            <select name="catchup_type">
              <option value="1">Standard</option>
              <option value="2">Append</option>
              <option value="3">Shift</option>
              <option value="4">Xtream Codes</option>
              <option value="8">Xtream Codes 60</option>
              <option value="5">Stalker</option>
              <option value="6">Flussonic</option>
              <option value="7">VoD</option>
            </select>
          </div>
        </div>
      </fieldset>

      <fieldset id="fsVod"><legend>Video on Demand</legend>
        <div class="field">
          <label>VOD playlist format</label>
          <select name="playlist_type">
            <option value="m3u">M3U/M3U8</option>
            <option value="txt">TXT</option>
          </select>
        </div>
      </fieldset>

      <fieldset><legend>Picons &amp; bouquets</legend>
        <div class="field checkbox"><input type="checkbox" name="picons" id="picons"><label for="picons">Download picons</label></div>
        <div class="field">
          <label>Bouquet creation strategy</label>
          <select name="create_bouquets_strategy">
            <option value="0">Only bouquets for groups</option>
            <option value="1">Only bouquet for 'All Channels'</option>
            <option value="2">Bouquets for 'All Channels' and groups</option>
            <option value="3">Bouquet for provider and sub-bouquets for groups</option>
          </select>
        </div>
        <div class="field">
          <label>Channel ordering criteria</label>
          <select name="ch_order_strategy">
            <option value="0">Use provider order</option>
            <option value="1">By channel number</option>
            <option value="2">Alphabetically</option>
          </select>
        </div>
      </fieldset>

      <div class="field checkbox"><input type="checkbox" name="auto_updates" id="autoupdates"><label for="autoupdates">Include in scheduled auto updates</label></div>

      <div class="modal-actions">
        <button type="button" class="btn-secondary" id="btnCancel">Cancel</button>
        <button type="submit" class="btn-primary" id="btnSave">Save</button>
      </div>
    </form>
  </div>
</div>

<div class="modal-backdrop" id="backdropSubst">
  <div class="modal" style="max-width:760px">
    <h2 id="substTitle">Substitutions</h2>
    <p class="subst-hint">Override a channel's name, EPG id, service type, or catch-up type when the provider's own data is missing or wrong. Each override is one "key:value" line; the key is matched from the playlist by a regex (M3U) or is the provider's numeric stream/EPG id (Xtream Codes). See the README for details.</p>
    <div class="error" id="substError" style="display:none"></div>
    <div id="substSections"></div>
    <div class="modal-actions">
      <button type="button" class="btn-secondary" id="btnSubstCancel">Cancel</button>
      <button type="button" class="btn-primary" id="btnSubstSave">Save</button>
    </div>
  </div>
</div>

<script>
var TEXTS = {/*TEXTS*/};
var API = "api/providers";
var editingScheme = null;

function qs(sel, root) { return (root || document).querySelector(sel); }
function qsa(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

function fmtBool(v) { return v ? "yes" : "no"; }

function typeLabel(t) { return t === "Xtreeme" ? "Xtream Codes" : t; }

var ICONS = {
  edit: '<path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/>',
  substitutions: '<path d="M4 8h13l-3-3"/><path d="M20 16H7l3 3"/>',
  generate: '<path d="M20 11a8 8 0 0 0-14.5-4L4 9"/><path d="M4 4v5h5"/><path d="M4 13a8 8 0 0 0 14.5 4L20 15"/><path d="M20 20v-5h-5"/>',
  clear: '<path d="M9 20h11"/><path d="M5.5 16.5L4 15a2 2 0 0 1 0-2.8l8-8a2 2 0 0 1 2.8 0l4.700 4.700a2 2 0 0 1 0 2.8L12 19.200a2.800 2.800 0 0 1-4 0z"/><path d="M8.5 8.5l7 7"/>',
  remove: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v5"/><path d="M14 11v5"/>'
};

var refreshTimer = null;

function t(text, arg) {
  var result = TEXTS[text] || text;
  return arg === undefined ? result : result.replace("%s", function() { return arg; });
}

// translates the fixed texts of the page; runs once, before any data is added to it
function translatePage() {
  var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  var node;
  while ((node = walker.nextNode())) {
    var text = node.nodeValue.replace(/\\s+/g, " ").trim();
    if (TEXTS[text] && !/^(SCRIPT|STYLE)$/.test(node.parentNode.nodeName)) node.nodeValue = TEXTS[text];
  }
  document.title = t(document.title);
}

function iconButton(icon, title, style, action) {
  var btn = document.createElement("button");
  btn.type = "button";
  btn.className = style;
  btn.title = title;
  btn.setAttribute("aria-label", title);
  btn.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' + ICONS[icon] + "</svg>";
  btn.onclick = action;
  return btn;
}

function statusHtml(p) {
  var text = "", style = "status";
  if (p.updating) {
    text = p.progress >= 0 ? t("Fetching VoD items") + " " + p.progress + "%" : t("Generating bouquets\u2026");
  } else if (p.update_result === "ok") {
    text = t("Bouquets generated");
  } else if (p.update_result === "failed") {
    text = t("Bouquet generation failed");
    style += " failed";
  }
  return text ? '<div class="' + style + '">' + text + "</div>" : "";
}

function loadProviders() {
  clearTimeout(refreshTimer);
  fetch(API).then(function(r) { return r.json(); }).then(function(list) {
    var tbody = qs("#tbody");
    tbody.innerHTML = "";
    qs("#count").textContent = t("Providers: %s", list.length);
    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="empty">' + escapeHtml(t('No playlists yet. Click "Add provider" to create one.')) + '</td></tr>';
      return;
    }
    list.forEach(function(p) {
      var tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(p.iptv_service_provider) + statusHtml(p) + "</td>" +
        '<td><span class="type-badge">' + escapeHtml(typeLabel(p.type)) + "</span></td>" +
        "<td style='max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap'>" + escapeHtml(p.url) + "</td>" +
        "<td>" + escapeHtml(p.scheme) + "</td>" +
        '<td class="actions"></td>';
      var actionsTd = tr.querySelector(".actions");
      actionsTd.appendChild(iconButton("edit", t("Edit"), "btn-secondary", function() { openEdit(p); }));
      var substBtn = iconButton("substitutions", t("Substitutions"), "btn-secondary", function() { openSubstitutions(p); });
      if (p.type !== "M3U" && p.type !== "Xtreeme") substBtn.style.visibility = "hidden";  // keeps the columns of icons aligned
      actionsTd.appendChild(substBtn);
      var generateBtn = iconButton("generate", t("Generate bouquets"), "btn-primary", function() { providerAction(p, "generate"); });
      var clearBtn = iconButton("clear", t("Clear all data"), "btn-secondary", function() { clearData(p); });
      var delBtn = iconButton("remove", t("Delete provider"), "btn-danger", function() { deleteProvider(p); });
      [generateBtn, clearBtn, delBtn].forEach(function(btn) {
        btn.disabled = p.updating;
        actionsTd.appendChild(btn);
      });
      tbody.appendChild(tr);
    });
    if (list.some(function(p) { return p.updating; })) {
      clearTimeout(refreshTimer);
      refreshTimer = setTimeout(loadProviders, 2000);
    }
  }).catch(function() {
    refreshTimer = setTimeout(loadProviders, 5000);
  });
}

function providerAction(p, action) {
  fetch(API + "/" + encodeURIComponent(p.scheme) + "/" + action, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
    .then(function(r) {
      if (!r.ok) return r.json().then(function(j) { alert(j.error || t("Request failed")); });
    })
    .then(loadProviders)
    .catch(function(err) { alert(String(err)); });
}

function clearData(p) {
  if (!confirm(t('Remove the bouquets, EPG sources, picons and VoD data of "%s"? The provider itself is kept.', p.iptv_service_provider))) return;
  providerAction(p, "clear");
}

function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, function(c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

function setFormValues(data) {
  var form = qs("#providerForm");
  qsa("input, select", form).forEach(function(el) {
    var name = el.name;
    if (!name || name === "scheme") return;
    if (el.type === "checkbox") {
      el.checked = !!data[name];
    } else if (data[name] !== undefined && data[name] !== null) {
      el.value = data[name];
    } else {
      el.value = el.tagName === "SELECT" ? el.value : el.defaultValue;
    }
  });
}

function updateVisibility() {
  var type = qs("#fType").value;
  qs("#fsM3U").style.display = type === "M3U" ? "" : "none";
  qs("#fsUserPass").style.display = (type === "Xtreeme" || type === "TVH") ? "" : "none";
  qs("#fsStalker").style.display = type === "Stalker" ? "" : "none";
  qs("#fNoVodWrap").style.display = (type === "Xtreeme" || type === "Stalker") ? "" : "none";
  qs("#fsEpg").style.display = type !== "VOD" ? "" : "none";
  qs("#fsPlayback").style.display = type !== "VOD" ? "" : "none";
  qs("#fOutputFormatWrap").style.display = (type === "Xtreeme" || type === "Stalker") ? "" : "none";
  qs("#fCatchupTypeWrap").style.display = (type === "Xtreeme" || type === "M3U") ? "" : "none";
  qs("#fsVod").style.display = type === "VOD" ? "" : "none";
  var catchupSel = qs("#fCatchupTypeWrap select");
  qsa("option", catchupSel).forEach(function(o) {
    o.hidden = o.disabled = type === "Xtreeme" && o.value !== "4" && o.value !== "8";
  });
  if (type === "Xtreeme" && catchupSel.value !== "4" && catchupSel.value !== "8") catchupSel.value = "4";
  qs("#fSchemeWrap input").disabled = !!editingScheme;
  qs("#fType").disabled = !!editingScheme;
}

function openAdd() {
  editingScheme = null;
  qs("#modalTitle").textContent = t("Add provider");
  qs("#providerForm").reset();
  setFormValues({});
  qs("#fSchemeWrap input").value = "";
  qs("#fSchemeWrap input").placeholder = "";
  hideError();
  updateVisibility();
  qs("#backdrop").classList.add("open");
}

function openEdit(p) {
  editingScheme = p.scheme;
  qs("#modalTitle").textContent = t("Edit provider: %s", p.iptv_service_provider);
  qs("#fType").value = p.type;
  setFormValues(p);
  qs("#fSchemeWrap input").value = "";
  qs("#fSchemeWrap input").placeholder = p.scheme;
  hideError();
  updateVisibility();
  qs("#backdrop").classList.add("open");
}

function closeModal() {
  qs("#backdrop").classList.remove("open");
}

function showError(msg) {
  var el = qs("#formError");
  el.textContent = msg;
  el.style.display = "";
}
function hideError() {
  qs("#formError").style.display = "none";
}

function collectFormData() {
  var form = qs("#providerForm");
  var data = {};
  qsa("input, select", form).forEach(function(el) {
    if (!el.name) return;
    if (el.type === "checkbox") {
      data[el.name] = el.checked;
    } else if (el.type === "number") {
      data[el.name] = el.value === "" ? 0 : Number(el.value);
    } else {
      data[el.name] = el.value;
    }
  });
  if (data.catchup_type !== undefined) data.catchup_type = Number(data.catchup_type);
  return data;
}

function deleteProvider(p) {
  if (!confirm(t('Permanently remove provider "%s"?', p.iptv_service_provider))) return;
  fetch(API + "/" + encodeURIComponent(p.scheme), { method: "DELETE" }).then(function(r) {
    if (r.ok) loadProviders();
    else r.json().then(function(j) { alert(j.error || t("Delete failed")); });
  });
}

qs("#btnAdd").onclick = openAdd;
qs("#btnCancel").onclick = closeModal;
qs("#fType").onchange = updateVisibility;

qs("#providerForm").onsubmit = function(ev) {
  ev.preventDefault();
  hideError();
  var data = collectFormData();
  var url = editingScheme ? API + "/" + encodeURIComponent(editingScheme) : API;
  var method = editingScheme ? "PUT" : "POST";
  fetch(url, { method: method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) })
    .then(function(r) { return r.json().then(function(j) { return { ok: r.ok, body: j }; }); })
    .then(function(res) {
      if (!res.ok) { showError(res.body.error || t("Save failed")); return; }
      closeModal();
      loadProviders();
    })
    .catch(function(err) { showError(String(err)); });
};

var SUBST_API = "api/substitutions";
var SUBST_TYPES = [
  { key: "servicename", label: t("Channel name overrides"), hint: t("Value replaces the channel's display name.") },
  { key: "epgid", label: t("EPG id overrides"), hint: t("Value replaces the id used to match this channel's EPG data.") },
  { key: "servicetype", label: t("Service type overrides"), hint: t("Value is the Enigma2 playback system for this channel: 1 = DVB, 4097 = GStreamer/HiSilicon, 5002 = Exteplayer3.") },
  { key: "catchuptype", label: t("Catch-up type overrides"), hint: t("Value is the playback system used for catch-up on this channel (M3U providers only), same values as above.") }
];
var substProvider = null;

function openSubstitutions(p) {
  substProvider = p;
  qs("#substTitle").textContent = t("Substitutions: %s", p.iptv_service_provider);
  hideSubstError();
  fetch(SUBST_API + "/" + encodeURIComponent(p.scheme)).then(function(r) { return r.json(); }).then(function(data) {
    buildSubstSections(data);
    qs("#backdropSubst").classList.add("open");
  }).catch(function(err) { alert(String(err)); });
}

function buildSubstSections(data) {
  var wrap = qs("#substSections");
  wrap.innerHTML = "";
  SUBST_TYPES.forEach(function(meta) {
    if (meta.key === "catchuptype" && substProvider.type !== "M3U") return;
    var fs = document.createElement("fieldset");
    fs.dataset.type = meta.key;
    var legend = document.createElement("legend");
    legend.textContent = meta.label;
    fs.appendChild(legend);
    var hint = document.createElement("div");
    hint.className = "subst-hint";
    hint.textContent = meta.hint;
    fs.appendChild(hint);
    var rulesDiv = document.createElement("div");
    rulesDiv.className = "rules";
    fs.appendChild(rulesDiv);
    (data[meta.key] || []).forEach(function(rule) { addRuleBlock(rulesDiv, rule); });
    var addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn-secondary";
    addBtn.textContent = "+ " + t("Add rule");
    addBtn.onclick = function() { addRuleBlock(rulesDiv, {}); };
    fs.appendChild(addBtn);
    wrap.appendChild(fs);
  });
}

function addRuleBlock(rulesDiv, rule) {
  var showRegex = substProvider.type === "M3U";
  var block = document.createElement("div");
  block.className = "rule-block";
  block.innerHTML =
    (showRegex ?
      '<div class="row">' +
        '<div class="field"><label>' + escapeHtml(t("Match against")) + '</label><select class="r-line">' +
          '<option value="#EXTINF">#EXTINF line</option>' +
          '<option value="#URL">' + escapeHtml(t("Resolved stream URL")) + '</option>' +
        '</select></div>' +
        '<div class="field"><label>' + escapeHtml(t("Search regex (one capture group)")) + '</label><input type="text" class="r-regex" placeholder="tvg-id=&quot;(.*?)&quot;"></div>' +
      '</div>' : '') +
    '<div class="field"><label>' + escapeHtml(t("Overrides (one per line: key:value)")) + '</label><textarea class="r-content" rows="4" placeholder="' +
      (showRegex ? "805:AAAA 1&#10;806:BBBB 1" : "12345:Custom Channel Name") + '"></textarea></div>' +
    '<div class="modal-actions"><button type="button" class="btn-danger r-remove">' + escapeHtml(t("Remove rule")) + '</button></div>';
  if (showRegex) {
    block.querySelector(".r-line").value = rule.search_line || "#EXTINF";
    block.querySelector(".r-regex").value = rule.search_regex || "";
  }
  block.querySelector(".r-content").value = (rule.content || []).join("\\n");
  block.querySelector(".r-remove").onclick = function() { block.remove(); };
  rulesDiv.appendChild(block);
}

function collectSubstData() {
  var result = {};
  qsa("#substSections fieldset").forEach(function(fs) {
    var rules = [];
    qsa(".rule-block", fs).forEach(function(block) {
      var lineSel = block.querySelector(".r-line");
      var regexInp = block.querySelector(".r-regex");
      rules.push({
        search_line: lineSel ? lineSel.value : "#EXTINF",
        search_regex: regexInp ? regexInp.value : "",
        content: block.querySelector(".r-content").value
      });
    });
    result[fs.dataset.type] = rules;
  });
  return result;
}

function closeSubstModal() { qs("#backdropSubst").classList.remove("open"); }
function showSubstError(msg) { var el = qs("#substError"); el.textContent = msg; el.style.display = ""; }
function hideSubstError() { qs("#substError").style.display = "none"; }

qs("#btnSubstCancel").onclick = closeSubstModal;
qs("#btnSubstSave").onclick = function() {
  hideSubstError();
  var data = collectSubstData();
  fetch(SUBST_API + "/" + encodeURIComponent(substProvider.scheme), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) })
    .then(function(r) { return r.json().then(function(j) { return { ok: r.ok, body: j }; }); })
    .then(function(res) {
      if (!res.ok) { showSubstError(res.body.error || t("Save failed")); return; }
      closeSubstModal();
    })
    .catch(function(err) { showSubstError(String(err)); });
};

var SETTINGS_API = "api/settings";

function settingField(item) {
  var field = document.createElement("div");
  var id = "set_" + item.key;
  var label = '<label for="' + id + '">' + escapeHtml(item.label) + (item.restart ? " *" : "") + "</label>";
  var control;
  if (item.type === "select") {
    control = '<select id="' + id + '">' + item.choices.map(function(c) {
      return '<option value="' + escapeHtml(c[0]) + '">' + escapeHtml(c[1]) + "</option>";
    }).join("") + "</select>";
  } else {
    var type = { bool: "checkbox", time: "time", number: "number", text: "text" }[item.type];
    control = '<input type="' + type + '" id="' + id + '">';
  }
  field.id = "wrap_" + item.key;
  field.className = item.type === "bool" ? "field checkbox" : "field";
  field.innerHTML = (item.type === "bool" ? control + label : label + control) +
    (item.help ? '<div class="help">' + escapeHtml(item.help) + "</div>" : "");
  var el = field.querySelector("#" + id);
  el.setAttribute("data-key", item.key);
  if (item.type === "bool") el.checked = item.value;
  else el.value = item.value;
  return field;
}

function updateSettingsVisibility() {
  var custom = qs("#set_download_location").value === "custom";
  qs("#wrap_download_folder").style.display = custom ? "" : "none";
  var scheduled = qs("#set_schedule").checked;
  ["scheduletime", "day0", "day1", "day2", "day3", "day4", "day5", "day6"].forEach(function(key) {
    qs("#wrap_" + key).style.display = scheduled ? "" : "none";
  });
}

function showSettingsError(msg) {
  var el = qs("#settingsError");
  el.textContent = msg;
  el.style.display = "";
  el.scrollIntoView({ block: "nearest" });
}

function closeSettings() { qs("#backdropSettings").classList.remove("open"); }

function openSettings() {
  fetch(SETTINGS_API).then(function(r) { return r.json(); }).then(function(sections) {
    var container = qs("#settingsFields");
    container.innerHTML = "";
    sections.forEach(function(section) {
      var fieldset = document.createElement("fieldset");
      fieldset.innerHTML = "<legend>" + escapeHtml(section.title) + "</legend>";
      section.items.forEach(function(item) { fieldset.appendChild(settingField(item)); });
      container.appendChild(fieldset);
    });
    qs("#set_download_location").onchange = updateSettingsVisibility;
    qs("#set_schedule").onchange = updateSettingsVisibility;
    updateSettingsVisibility();
    qs("#settingsError").style.display = "none";
    qs("#backdropSettings").classList.add("open");
  }).catch(function(err) { alert(String(err)); });
}

qs("#btnSettings").onclick = openSettings;
qs("#btnSettingsCancel").onclick = closeSettings;
qs("#settingsForm").onsubmit = function(ev) {
  ev.preventDefault();
  qs("#settingsError").style.display = "none";
  var data = {};
  qsa("[data-key]", qs("#settingsFields")).forEach(function(el) {
    data[el.getAttribute("data-key")] = el.type === "checkbox" ? el.checked : el.value;
  });
  fetch(SETTINGS_API, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) })
    .then(function(r) { return r.json().then(function(j) { return { ok: r.ok, body: j }; }); })
    .then(function(res) {
      if (!res.ok) { showSettingsError(res.body.error || t("Save failed")); return; }
      closeSettings();
    })
    .catch(function(err) { showSettingsError(String(err)); });
};

translatePage();
loadProviders();
</script>
</body>
</html>
"""
