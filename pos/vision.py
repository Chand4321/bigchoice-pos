import os
import time
from typing import Optional
from google import genai
from google.genai import types
from google.genai.errors import ServerError
from pydantic import BaseModel, Field

DEFAULT_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3-flash",
    "gemini-2.5-flash",
]


class BagDetails(BaseModel):
    brand_name: str = Field(
        default="",
        description="Brand name if clearly visible on the bag body or tag/label; empty string if unclear.",
    )
    brand_clear: bool = Field(
        default=False,
        description="True only if brand name is clearly legible without guessing.",
    )
    bag_type: str = Field(
        default="Bag",
        description="Short bag category e.g. Trolley Suitcase, Backpack, Duffel, Sling Bag, Handbag, Laptop Bag.",
    )
    color: str = Field(
        default="",
        description="Primary color of the bag e.g. Black, Navy Blue, Matte Grey, Tan Brown.",
    )
    suggested_warranty_months: int = Field(
        default=0,
        description="Suggested warranty in months (0, 1, 3, 6, 12, or 24) based on typical luggage/bag norms.",
    )
    notes: Optional[str] = Field(
        default="",
        description="Brief 3-6 word physical detail e.g. 4-wheel hard shell, 15-inch.",
    )


def _models_to_try() -> list[str]:
    env_models = os.environ.get("GEMINI_MODELS", "").strip()
    if env_models:
        return [m.strip() for m in env_models.split(",") if m.strip()]
    primary = os.environ.get("GEMINI_MODEL", "").strip()
    models = ([primary] if primary else []) + DEFAULT_MODELS
    seen = []
    for m in models:
        if m and m not in seen:
            seen.append(m)
    return seen


def detect_bag_details(
    main_image_bytes: bytes,
    mime_type: str = "image/jpeg",
    tag_image_bytes: bytes | None = None,
) -> BagDetails:
    api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY in Django server environment.")

    client = genai.Client(api_key=api_key)

    contents = []
    if main_image_bytes:
        contents.append(types.Part.from_bytes(data=main_image_bytes, mime_type=mime_type or "image/jpeg"))
    if tag_image_bytes:
        contents.append(types.Part.from_bytes(data=tag_image_bytes, mime_type=mime_type or "image/jpeg"))

    prompt = (
        "you are a AI used in application backend to identify 3 values[brand_name, bag_type, color] from a bag photo and optional hangtag/label photo. "
        "bag_type is a short category name e.g. Trolley Suitcase, Backpack, Duffel, Sling Bag, Handbag, Laptop Bag. "
        "Inspect this bag photo (and tag photo if provided). "
        "Identify the brand name only if clearly visible on the bag or hangtag/label; "
        "if hidden on a suitcase tag or unclear, set brand_clear=false and brand_name=''. "
        "Identify bag_type, primary color, and suggested_warranty_months (0 if unbranded/basic, "
        "1, 3, 6, 12, or 24 if applicable)."
    )
    contents.append(prompt)

    last_error: Exception | None = None

    for model_name in _models_to_try():
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=BagDetails,
                        temperature=0.1,
                    ),
                )
                if response.parsed is not None:
                    return response.parsed
                raw_text = (response.text or "").strip()
                if raw_text:
                    return BagDetails.model_validate_json(raw_text)
                raise RuntimeError("Empty response from model.")
            except ServerError as exc:
                last_error = exc
                if exc.code == 503 and attempt == 0:
                    time.sleep(0.4)
                    continue
                break
            except Exception as exc:
                last_error = exc
                break

    raise RuntimeError(f"All models busy/failed ({last_error})")
