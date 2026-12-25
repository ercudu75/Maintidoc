"""One optional OCR.space attempt for a labeled alarm panel."""

from io import BytesIO
import os

import httpx
from PIL import Image

from .cloud_text import OCR_SPACE_KEY


class OCRSpaceFallback:
    def __init__(self, check_current):
        self.check_current = check_current
        self.key = os.getenv(OCR_SPACE_KEY, '').strip()
        self.outcome = None

    def __call__(self, photo):
        from .provider_policy import provider_allowed
        if not provider_allowed('OCR.space', category='photo'):
            self.outcome = 'policy_blocked'
            return ''
        if self.outcome is not None:
            return ''
        if not self.key:
            self.outcome = 'missing_key'
            return ''

        # Only forward normalized pixels. The public free endpoint has a 1 MB limit.
        with Image.open(BytesIO(photo)) as image:
            image = image.convert('RGB')
            for quality in (91, 80):
                buffer = BytesIO()
                image.save(buffer, format='JPEG', quality=quality, optimize=True)
                payload = buffer.getvalue()
                if len(payload) < 1_000_000:
                    break
            else:
                self.outcome = 'image_too_large'
                return ''

        self.check_current()
        try:
            with httpx.Client(timeout=httpx.Timeout(6, connect=3), trust_env=False) as http:
                response = http.post(
                    'https://api.ocr.space/parse/image',
                    headers={'apikey': self.key},
                    data={'OCREngine': '2', 'detectOrientation': 'true', 'scale': 'true'},
                    files={'file': ('panel.jpg', payload, 'image/jpeg')},
                )
        except httpx.RequestError:
            self.outcome = 'transport_error'
            return ''
        if not response.is_success:
            self.outcome = f'http_{response.status_code}'
            return ''
        try:
            result = response.json()
            if result['IsErroredOnProcessing'] or result['OCRExitCode'] != 1:
                raise ValueError('Incomplete OCR')
            (page,) = result['ParsedResults']
            text = page['ParsedText']
            if not isinstance(text, str) or len(text) > 1200:
                raise ValueError('Unexpected OCR text')
        except (KeyError, TypeError, ValueError):
            self.outcome = 'invalid_output'
            return ''
        self.outcome = 'completed'
        return text
