"""Structured Gemini responses and deterministic replay of the same pipeline."""

from collections.abc import Callable
import json
from pathlib import Path
import re
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_MODEL = "gemini-3.8-flash"
PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


class ModelError(Exception):
    pass


class AwaitingResponse(ModelError):
    """An external model request is ready for a manual evidence run."""


def object_of(**fields):
    return {"type": "object", "properties": fields, "required": list(fields)}


def array_of(item, minimum=0, maximum=10):
    return {"type": "array", "items": item, "minItems": minimum, "maxItems": maximum}


def one_of(*values):
    return {"type": "string", "enum": list(values)}


TEXT = {"type": "string"}
IDS = array_of(TEXT, maximum=6)
SLIDE_DESIGN = object_of(
    motif=one_of("portal", "contours", "grid", "path"),
    anchor=one_of("left", "center", "right"),
    scale=one_of("compact", "wide"),
    emphasis=array_of(TEXT, maximum=1),
)
SCHEMAS = {
    "extract": object_of(stories=array_of(object_of(
        event_id=TEXT, title=TEXT, rationale=TEXT,
        facts=array_of(object_of(source_id=TEXT, evidence=TEXT, statement=TEXT), 1, 3),
    ), maximum=2)),
    "draft": object_of(posts=array_of(object_of(
        event_id=TEXT, caption=TEXT, caption_fact_ids=IDS,
        slides=array_of(object_of(title=TEXT, body=TEXT, fact_ids=IDS), 4, 4),
    ), maximum=2)),
    "review": object_of(verdicts=array_of(object_of(
        event_id=TEXT, verdict={"type": "string", "enum": ["pass", "hold"]},
        issues=array_of(object_of(location=TEXT, claim=TEXT, reason=TEXT), maximum=12),
    ), maximum=2)),
    "design": object_of(designs=array_of(object_of(
        event_id=TEXT, slides=array_of(SLIDE_DESIGN, 4, 4),
    ), maximum=2)),
}


def check_schema(value, schema, path="response"):
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict):
            raise ModelError(f"{path} must be an object")
        if value.keys() != schema["properties"].keys():
            raise ModelError(f"{path} has missing or unexpected fields")
        for key, item in value.items():
            check_schema(item, schema["properties"][key], f"{path}.{key}")
    elif kind == "array":
        if not isinstance(value, list) or not schema["minItems"] <= len(value) <= schema["maxItems"]:
            raise ModelError(f"{path} has invalid array length")
        for index, item in enumerate(value):
            check_schema(item, schema["items"], f"{path}[{index}]")
    elif not isinstance(value, str) or not value.strip() or ("enum" in schema and value not in schema["enum"]):
        raise ModelError(f"{path} has an invalid string value")


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def stage_prompt(stage):
    return (PROMPTS / f"{stage}.txt").read_text(encoding="utf-8").strip()


def request_text(stage, payload, include_schema=False):
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    schema = "\n\nResponse JSON schema:\n" + json.dumps(SCHEMAS[stage], indent=2) if include_schema else ""
    return stage_prompt(stage) + schema + "\n\nInput JSON:\n" + body + "\n"


class Gemini:
    def __init__(self, key, model=DEFAULT_MODEL, opener: Callable = urlopen, pause=sleep):
        if not key:
            raise ModelError("GEMINI_API_KEY is missing")
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", model):
            raise ModelError("Invalid Gemini model ID")
        self.key = key
        self.name = model
        self.opener = opener
        self.pause = pause
        self.records = {}

    def complete(self, stage, payload):
        body = {
            "systemInstruction": {"parts": [{"text": stage_prompt(stage)}]},
            "contents": [{"role": "user", "parts": [{"text": json.dumps(payload, ensure_ascii=False)}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseJsonSchema": SCHEMAS[stage]},
        }
        if self.name in {DEFAULT_MODEL, "gemini-3.6-flash"}:
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": "low"}
        request = Request(f"https://generativelanguage.googleapis.com/v1beta/models/{self.name}:generateContent",
                          data=json.dumps(body).encode("utf-8"),
                          headers={"Content-Type": "application/json", "x-goog-api-key": self.key})
        for attempt, timeout in enumerate((60, 105)):
            try:
                with self.opener(request, timeout=timeout) as response:
                    result = json.load(response)
                candidates = result.get("candidates", [])
                if not candidates or candidates[0].get("finishReason") != "STOP":
                    raise ModelError(f"Gemini did not return a complete {stage} response")
                parts = candidates[0].get("content", {}).get("parts", [])
                answer = json.loads("".join(part.get("text", "") for part in parts if not part.get("thought")))
                check_schema(answer, SCHEMAS[stage])
                self.records[stage] = answer
                return answer
            except HTTPError as error:
                error.close()
                if attempt or error.code not in {429, 500, 502, 503, 504}:
                    raise ModelError(f"Gemini HTTP {error.code} during {stage}") from None
            except TimeoutError:
                if attempt:
                    raise ModelError(f"Gemini timed out during {stage}") from None
            except URLError:
                if attempt:
                    raise ModelError(f"Gemini connection failed during {stage}") from None
            except (json.JSONDecodeError, TypeError, KeyError, AttributeError):
                raise ModelError(f"Gemini returned malformed data during {stage}") from None
            self.pause(3)
        raise ModelError(f"Gemini failed during {stage}")


class Replay:
    def __init__(self, responses, name="recorded responses"):
        self.records = responses
        self.name = name

    def complete(self, stage, payload):
        if stage not in self.records:
            raise ModelError(f"Recorded response missing for {stage}")
        answer = self.records[stage]
        check_schema(answer, SCHEMAS[stage])
        return answer


class Exchange:
    """Use a frozen source batch with an external chat UI when running a manual demo."""

    def __init__(self, folder):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.records = {}
        self.name = "Manual model exchange"

    def complete(self, stage, payload):
        request = self.folder / f"{stage}.request.txt"
        answer = self.folder / f"{stage}.response.json"
        text = request_text(stage, payload, include_schema=True)
        if answer.exists() and request.is_file() and request.read_text(encoding="utf-8") != text:
            raise ModelError(f"Recorded {stage} response belongs to a different request")
        request.write_text(text, encoding="utf-8")
        if not answer.is_file():
            raise AwaitingResponse(f"Run {request} in the model and save the JSON response as {answer}")
        try:
            data = read_json(answer)
        except (OSError, ValueError):
            raise ModelError(f"Invalid response file {answer.name}") from None
        check_schema(data, SCHEMAS[stage])
        self.records[stage] = data
        return data
