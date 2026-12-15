import logging
from flask import Blueprint, Response, jsonify, request
from mutagen import MutagenError

from backend.services.editor import describe, lookup, save_edit
from backend.services.tags import MAX_COVER, image_type, read_tags

bp = Blueprint('editor', __name__)


@bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400


@bp.errorhandler(OSError)
@bp.errorhandler(MutagenError)
def file_error(error):
    logging.exception('Audio metadata operation failed')
    return jsonify(error='文件读写失败，请检查目录权限、空间及文件是否被占用'), 500


@bp.route('/api/downloads/<download_id>/metadata', methods=['GET', 'POST'])
def metadata(download_id):
    if request.method == 'GET':
        return jsonify(describe(*lookup(download_id)))
    if request.content_length is None or request.content_length > MAX_COVER + 65536:
        return jsonify(error='封面不能超过 8 MB'), 413
    upload = request.files.get('cover')
    cover = upload.read(MAX_COVER + 1) if upload is not None else None
    if cover is not None:
        image_type(cover)
    return jsonify(save_edit(download_id, request.form, cover))


@bp.route('/api/downloads/<download_id>/cover')
def cover(download_id):
    _, path = lookup(download_id)
    _, data = read_tags(path)
    if not data:
        return '', 404
    return Response(data, mimetype=image_type(data), headers={
        'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-cache'})
