import base64
import binascii
import re
from io import BytesIO
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework import serializers

MAX_IMAGE_SIZE_MB = 2
MAX_IMAGE_BYTES = MAX_IMAGE_SIZE_MB * 1024 * 1024
MAX_IMAGE_SIDE = 800
DATA_URI_PREFIX = "data:image/webp;base64,"
DATA_URI_PATTERN = re.compile(r"^data:image/[a-zA-Z0-9.+-]+;base64,(?P<data>.*)\Z", re.DOTALL)

INVALID_IMAGE = "Upload a valid image (JPG, PNG, WEBP or GIF)."
INVALID_BASE64 = "Send the image as a base64 string, for example data:image/png;base64,iVBORw0KGgo..."
IMAGE_TOO_LARGE = f"Image must be {MAX_IMAGE_SIZE_MB} MB or smaller."


def image_to_base64(raw: bytes) -> str:
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValidationError(IMAGE_TOO_LARGE)
    try:
        with Image.open(BytesIO(raw)) as image:
            image.load()
            if image.format == "WEBP" and max(image.size) <= MAX_IMAGE_SIDE:
                return DATA_URI_PREFIX + base64.b64encode(raw).decode()
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            buffer = BytesIO()
            image.save(buffer, "WEBP", quality=80)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ValidationError(INVALID_IMAGE)
    return DATA_URI_PREFIX + base64.b64encode(buffer.getvalue()).decode()


def base64_to_bytes(text: str) -> bytes:
    match = DATA_URI_PATTERN.match(text)
    encoded = re.sub(r"\s", "", match["data"] if match else text)
    if len(encoded) > MAX_IMAGE_BYTES * 4 // 3 + 4:
        raise ValidationError(IMAGE_TOO_LARGE)
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError(INVALID_BASE64)


def file_path_to_base64(value: str) -> str:
    if not value or value.startswith("data:image/"):
        return value
    try:
        return image_to_base64((Path(settings.MEDIA_ROOT) / value).read_bytes())
    except (OSError, ValidationError):
        return ""


class Base64ImageInput(forms.FileInput):
    def value_from_datadict(self, data, files, name):
        return files.get(name) or data.get(name)

    def value_omitted_from_data(self, data, files, name):
        return name not in data and name not in files


class Base64ImageField(forms.Field):
    widget = Base64ImageInput

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        super().__init__(*args, **kwargs)

    def to_python(self, value) -> str:
        if value in self.empty_values:
            return ""
        if hasattr(value, "read"):
            if value.size > MAX_IMAGE_BYTES:
                raise ValidationError(IMAGE_TOO_LARGE)
            value.seek(0)
            return image_to_base64(value.read())
        if not isinstance(value, str):
            raise ValidationError(INVALID_BASE64)
        return image_to_base64(base64_to_bytes(value.strip()))


class Base64ImageAdminForm(forms.ModelForm):
    IMAGE_FIELD = ""

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get(self.IMAGE_FIELD):
            cleaned_data[self.IMAGE_FIELD] = getattr(self.instance, self.IMAGE_FIELD, "")
        return cleaned_data


class ImageDataField(serializers.CharField):
    def __init__(self, **kwargs):
        kwargs.setdefault("read_only", True)
        kwargs.setdefault("default", None)
        super().__init__(**kwargs)

    def to_representation(self, value):
        return value or None