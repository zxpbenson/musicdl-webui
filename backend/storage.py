import json
import os
import threading
from backend.config import DOWNLOADS_PATH, FAVORITES_PATH


class JsonStore:
    '''Records in a JSON file, rewritten atomically under a lock.'''
    def __init__(self, path, key_field='key'):
        self._path = path
        self._key_field = key_field
        self._lock = threading.Lock()
        self._items = {}
        self._load()

    def _load(self):
        try:
            with open(self._path, encoding='utf-8') as fp:
                raw = json.load(fp)
        except FileNotFoundError:
            return
        except Exception as err:
            print(f'  ⚠  {os.path.basename(self._path)} unreadable, starting empty: {err}')
            return
        for item in raw.get('items', []) if isinstance(raw, dict) else []:
            if isinstance(item, dict) and item.get(self._key_field):
                self._items[item[self._key_field]] = item

    def _flush(self, strict=False):
        '''Caller holds the lock. A failed write must not kill the request.'''
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            tmp = self._path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as fp:
                json.dump({'version': 1, 'items': list(self._items.values())},
                          fp, ensure_ascii=False, indent=1)
            os.replace(tmp, self._path)
        except Exception as err:
            if strict:
                raise
            print(f'  ⚠  {os.path.basename(self._path)} save failed: {err}')

    def replace(self, old_key, item):
        """Move a record in one JSON write. Reject stale or conflicting paths."""
        with self._lock:
            new_key = item[self._key_field]
            if old_key not in self._items or (new_key != old_key and new_key in self._items):
                raise ValueError('记录已变更或目标文件已存在，请刷新')
            previous = self._items.pop(old_key)
            self._items[new_key] = item
            try:
                self._flush(strict=True)
            except Exception:
                del self._items[new_key]
                self._items[old_key] = previous
                raise

    def add(self, item):
        '''Insert unless the key is already there.'''
        with self._lock:
            added = item[self._key_field] not in self._items
            if added:
                self._items[item[self._key_field]] = item
                self._flush()
            return added

    def put(self, item):
        '''Insert or replace.'''
        with self._lock:
            self._items[item[self._key_field]] = item
            self._flush()

    def remove(self, key):
        with self._lock:
            removed = self._items.pop(key, None) is not None
            if removed:
                self._flush()
            return removed

    def get(self, key):
        with self._lock:
            return self._items.get(key)

    def contains(self, key):
        with self._lock:
            return key in self._items

    def all(self):
        with self._lock:
            items = list(self._items.values())
        return sorted(items, key=lambda item: item.get('added_at', 0), reverse=True)


FAVORITES = JsonStore(FAVORITES_PATH)
DOWNLOADS_STORE = JsonStore(DOWNLOADS_PATH, key_field='path')
