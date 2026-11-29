from django.conf import settings
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible


class UnavailablePrivateAssetStorage(Storage):
    """Fail closed when no durable private object-storage provider is configured."""

    def _unavailable(self, *args, **kwargs):
        raise OSError(
            "Private digital-asset storage is not configured. "
            "Configure a private S3-compatible bucket before enabling digital delivery."
        )

    _open = _unavailable
    _save = _unavailable
    delete = _unavailable
    exists = _unavailable
    listdir = _unavailable
    size = _unavailable
    get_accessed_time = _unavailable
    get_created_time = _unavailable
    get_modified_time = _unavailable


@deconstructible
class PrivateAssetStorage(Storage):
    """Private storage adapter for local development and private S3-compatible buckets."""

    def __init__(self):
        backend = getattr(settings, "PRIVATE_ASSET_STORAGE_BACKEND", "filesystem")
        if backend == "s3":
            from storages.backends.s3 import S3Storage

            bucket_name = getattr(settings, "PRIVATE_ASSET_STORAGE_BUCKET", "")
            if not bucket_name:
                raise RuntimeError("PRIVATE_ASSET_STORAGE_BUCKET is required for S3 storage.")
            self._backend = S3Storage(
                bucket_name=bucket_name,
                region_name=getattr(settings, "PRIVATE_ASSET_STORAGE_REGION", "") or None,
                endpoint_url=getattr(settings, "PRIVATE_ASSET_STORAGE_ENDPOINT_URL", "") or None,
                addressing_style="path" if getattr(settings, "PRIVATE_ASSET_STORAGE_PATH_STYLE", False) else "virtual",
                default_acl=None,
                querystring_auth=True,
                querystring_expire=60,
                file_overwrite=False,
                custom_domain=None,
                # AWS S3 supports this request header. Some S3-compatible providers,
                # including Cloudflare R2, reject it because encryption is managed
                # automatically by the provider. Disable it explicitly for those
                # providers with PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION=false.
                object_parameters=(
                    {"ServerSideEncryption": "AES256"}
                    if getattr(settings, "PRIVATE_ASSET_STORAGE_SERVER_SIDE_ENCRYPTION", True)
                    else {}
                ),
            )
        elif backend == "filesystem":
            self._backend = FileSystemStorage(
                location=settings.PRIVATE_MEDIA_ROOT,
                base_url=None,
            )
        elif backend == "disabled":
            self._backend = UnavailablePrivateAssetStorage()
        else:
            raise RuntimeError(
                "PRIVATE_ASSET_STORAGE_BACKEND must be filesystem, s3, or disabled."
            )

    def _open(self, name, mode="rb"):
        return self._backend.open(name, mode)

    def _save(self, name, content):
        return self._backend.save(name, content)

    def delete(self, name):
        return self._backend.delete(name)

    def exists(self, name):
        return self._backend.exists(name)

    def listdir(self, path):
        return self._backend.listdir(path)

    def size(self, name):
        return self._backend.size(name)

    def get_accessed_time(self, name):
        return self._backend.get_accessed_time(name)

    def get_created_time(self, name):
        return self._backend.get_created_time(name)

    def get_modified_time(self, name):
        return self._backend.get_modified_time(name)

    def path(self, name):
        if isinstance(self._backend, FileSystemStorage):
            return self._backend.path(name)
        raise ValueError("Object-storage assets do not expose local filesystem paths.")

    def url(self, name):
        raise ValueError("Private digital assets do not have public URLs.")
