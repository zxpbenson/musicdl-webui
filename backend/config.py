import os


HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(HERE, 'static')
DOWNLOAD_DIR = os.path.join(HERE, 'downloads')
# Favourites must outlive a container, so they live on their own mount.
DATA_DIR = os.environ.get('DATA_DIR') or os.path.join(HERE, 'data')
FAVORITES_PATH = os.path.join(DATA_DIR, 'favorites.json')
DOWNLOADS_PATH = os.path.join(DATA_DIR, 'downloads.json')
os.makedirs(DOWNLOAD_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

# All sources we expose. Only Migu is enabled by default (per requirement);
# the others are one toggle away in the UI.
SUPPORTED_SOURCES = {
    'MiguMusicClient':    {'label': '咪咕音乐', 'short': 'Migu',    'default': True},
    'NeteaseMusicClient': {'label': '网易云音乐', 'short': 'Netease', 'default': False},
    'KuwoMusicClient':    {'label': '酷我音乐', 'short': 'Kuwo',    'default': False},
    'QQMusicClient':      {'label': 'QQ音乐',   'short': 'QQ',      'default': False},
    'KugouMusicClient':      {'label': '酷狗音乐', 'short': 'Kugou', 'default': False},
    'QianqianMusicClient':   {'label': '千千音乐', 'short': 'Qianqian', 'default': False},
    'FiveSingMusicClient':   {'label': '5sing', 'short': 'FiveSing', 'default': False},
    'StreetVoiceMusicClient': {'label': '街声', 'short': 'StreetVoice', 'default': False},
}
SOURCE_ORDER = list(SUPPORTED_SOURCES)

SEARCH_SIZE_PER_SOURCE = 8       # how many tracks to try to resolve per source
PER_SOURCE_TIMEOUT = 35          # seconds before a hanging source is abandoned
RESOLVE_TIMEOUT = 20             # a single favourite must resolve faster than a search
RESOLVE_TTL = 600                # reuse a live token this long before re-resolving
RESULT_EXT_TO_MIME = {
    'mp3': 'audio/mpeg', 'flac': 'audio/flac', 'wav': 'audio/wav',
    'm4a': 'audio/mp4', 'aac': 'audio/aac', 'ape': 'audio/x-ape', 'ogg': 'audio/ogg',
}
