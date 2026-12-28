from Components.SystemInfo import BoxInfo
from Tools.Directories import resolveFilename, isPluginInstalled, SCOPE_CONFIG
from os import path

# General variables
USER_FOLDER = path.realpath(resolveFilename(SCOPE_CONFIG)) + "/M3UIPTV"
PROVIDER_FOLDER = USER_FOLDER + "/%s"
USER_IPTV_PROVIDERS_FILE = USER_FOLDER + "/providers.xml"
USER_IPTV_PROVIDER_SUBSTITUTIONS_FILE = PROVIDER_FOLDER + "/substitutions.xml"
USER_IPTV_VOD_MOVIES_FILE = PROVIDER_FOLDER + "/vod-movies.json"
USER_IPTV_MOVIE_CATEGORIES_FILE = PROVIDER_FOLDER + "/movie-categories.json"
USER_IPTV_SERIES_CATEGORIES_FILE = PROVIDER_FOLDER + "/series-categories.json"
USER_IPTV_VOD_SERIES_FILE = PROVIDER_FOLDER + "/vod-series.json"
USER_IPTV_PROVIDER_INFO_FILE = PROVIDER_FOLDER + "/provider-info.json"
USER_IPTV_PROVIDER_BLACKLIST_FILE = PROVIDER_FOLDER + "/blacklist"
USER_IPTV_PROVIDER_VOD_MOVIES_BLACKLIST_FILE = PROVIDER_FOLDER + "/blacklist_movies"
USER_IPTV_PROVIDER_VOD_SERIES_BLACKLIST_FILE = PROVIDER_FOLDER + "/blacklist_series"

# User Agents
# (key, name, User-Agent). The key is saved in providers.xml, so never rename it. The User-Agent is also put in the
# service reference, so it must not contain ":" (ends the field) or "&" (starts the next HTTP header)
# HbbTV puts the version of the specification document in the User-Agent: 1.5.1 is HbbTV 2.0.2, 1.7.1 is 2.0.4
USER_AGENT_LIST = [
	("android", "Android 15", "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.6834.79 Mobile Safari/537.36"),
	("android16", "Android 16", "Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Mobile Safari/537.36"),
	("androidtv", "Android TV 12", "Mozilla/5.0 (Linux; Android 12; BRAVIA 4K VH2) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"),
	("ios", "iOS 17", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_7_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/132.0.6834.78 Mobile/15E148 Safari/604.1"),
	("ios26", "iOS 26 (Safari)", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1"),
	("appletv", "Apple TV", "AppleCoreMedia/1.0.0.23J582 (Apple TV; U; CPU OS 26_0 like Mac OS X; en_us)"),
	("windows", "Windows 11 (Edge)", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 Edg/131.0.2903.86"),
	("windows_chrome", "Windows 11 (Chrome)", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"),
	("macos", "macOS (Safari)", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15"),
	("linux", "Linux (Chrome)", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"),
	("vlc", "VLC 3.0.18", "VLC/3.0.18 LibVLC/3.0.11"),
	("vlc3021", "VLC 3.0.21", "VLC/3.0.21 LibVLC/3.0.21"),
	("kodi", "Kodi 21", "Kodi/21.2 (Linux; Android 12) Android/12 Sys_CPU/aarch64 App_Bitness/64 Version/21.2"),
	("tivimate", "TiviMate", "TiviMate/5.1.6 (Android 12)"),
	("smarters", "IPTV Smarters Pro", "IPTVSmartersPro"),
	("okhttp", "OkHttp 4", "okhttp/4.12.0"),
	("ffmpeg", "FFmpeg", "Lavf/61.7.100"),
	("hbbtv_111", "HbbTV 1.0", "HbbTV/1.1.1 (+PVR; Humax; HD-FOX+; 1.00.20; 1.0; ) CE-HTML/1.0"),
	("hbbtv_samsung", "HbbTV 2.0.2 (Samsung)", "Mozilla/5.0 (SMART-TV; Linux; Tizen 6.0) AppleWebKit/537.36 (KHTML, like Gecko) Version/6.0 TV Safari/537.36 HbbTV/1.5.1 (+DRM; Samsung; SmartTV2021; T-KSU2EUUABC; 1401; ; )"),
	("hbbtv_lg", "HbbTV 2.0.2 (LG)", "Mozilla/5.0 (Web0S; Linux/SmartTV) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/79.0.3945.79 Safari/537.36 HbbTV/1.5.1 (+DRM; LGE; OLED55CX; WEBOS5.0; 03.00.00; W20O; DTV_W20O; )"),
	("hbbtv_sony", "HbbTV 2.0.2 (Sony)", "Mozilla/5.0 (Linux; Andr0id 10; BRAVIA 4K UR2) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/88.0.4324.181 Safari/537.36 HbbTV/1.5.1 (+DRM; Sony; BRAVIA 4K UR2; PKG6.5.0; 2020; ; )"),
	("hbbtv_panasonic", "HbbTV 2.0.2 (Panasonic)", "Mozilla/5.0 (Linux) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/79.0.3945.79 Safari/537.36 HbbTV/1.5.1 (+DRM; Panasonic; VIERA 2021; 3.299; 4101-0003 0008-0000; _TV_MT16; )"),
	("hbbtv_201", "HbbTV 2.0.1", "Mozilla/5.0 (Linux; armv7l) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/88.0.4324.181 Safari/537.36 HbbTV/2.0.1 (+DRM; Vestel; MB181; 1.0.0.0; ; )"),
	("hbbtv_204", "HbbTV 2.0.4", "Mozilla/5.0 (Linux; armv7l) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/108.0.0.0 Safari/537.36 HbbTV/1.7.1 (+DRM; Philips; TPM191E; 1.0.0; ; )"),
]
USER_AGENTS = {key: user_agent for key, name, user_agent in USER_AGENT_LIST}

REQUEST_USER_AGENT = USER_AGENTS["windows"]

SERVICEAPP_AVAILABLE = isPluginInstalled("ServiceApp")
# 5002 is offered when something can play it: the ServiceApp plugin, or the built-in serviceext3 (FFPlayer), for which
# enigma2 sets "Ext3Service" only when its player is installed and ServiceApp does not take its place
EXTEPLAYER3_AVAILABLE = SERVICEAPP_AVAILABLE or bool(BoxInfo.getItem("Ext3Service"))
HISILICON_4097 = BoxInfo.getItem("mediaservice") == "servicehisilicon" and not BoxInfo.getItem("FFPlayerFor4097")
PLAYER_4097 = "FFPlayer" if BoxInfo.getItem("FFPlayerFor4097") else "HiSilicon" if HISILICON_4097 else "GStreamer"
# name of the 5002 player: images with the built-in FFPlayer play 5002 with it instead of Exteplayer3
PLAYER_5002 = "FFPlayer" if BoxInfo.getItem("Ext3Service") else "Exteplayer3"

# CatchUp types
CATCHUP_DEFAULT = 1
CATCHUP_APPEND = 2
CATCHUP_SHIFT = 3
CATCHUP_XTREME = 4
CATCHUP_STALKER = 5
CATCHUP_FLUSSONIC = 6
CATCHUP_VOD = 7
CATCHUP_XTREME_60 = 8

CATCHUP_DEFAULT_TEXT = "default"
CATCHUP_APPEND_TEXT = "append"
CATCHUP_SHIFT_TEXT = "shift"
CATCHUP_XTREME_TEXT = "xc"
CATCHUP_XTREME_TEXT_60 = "xc60"
CATCHUP_STALKER_TEXT = "stalker"
CATCHUP_FLUSSONIC_TEXT = "flussonic"
CATCHUP_VOD_TEXT = "vod"

CATCHUP_TYPES = {CATCHUP_DEFAULT: CATCHUP_DEFAULT_TEXT,
                 CATCHUP_APPEND: CATCHUP_APPEND_TEXT,
                 CATCHUP_SHIFT: CATCHUP_SHIFT_TEXT,
                 CATCHUP_XTREME: CATCHUP_XTREME_TEXT,
                 CATCHUP_XTREME_60: CATCHUP_XTREME_TEXT_60,
                 CATCHUP_STALKER: CATCHUP_STALKER_TEXT,
                 CATCHUP_FLUSSONIC: CATCHUP_FLUSSONIC_TEXT,
                 CATCHUP_VOD: CATCHUP_VOD_TEXT}
