"""Version numbers and controlled vocabularies for V4 Milestone 1."""

MANIFEST_VERSION = 1
JOB_VERSION = 1
RESULT_VERSION = 1

CHECKSUM_ALGORITHM = "sha256"

ASSET_TYPES = ("music", "narration", "ambient", "sfx", "stem", "other")
SOURCE_KINDS = ("manual_import", "generated")
GENERATION_STATUSES = ("imported", "completed", "failed", "cancelled")
ACTIVE_GENERATION_STATUSES = ("imported", "completed")
INACTIVE_GENERATION_STATUSES = ("failed", "cancelled")

COMMERCIAL_USE_VALUES = ("allowed", "conditional", "not_allowed", "unknown")

# Audio formats accepted by the Milestone 1 importer. The V3 engine/decoder used
# the same list. SoundFile must actually be able to probe the file; the
# extension alone is never enough.
ALLOWED_AUDIO_EXTENSIONS = (".wav", ".flac", ".ogg", ".mp3")
MAX_CHANNELS = 2

TAKES_MIN = 1
TAKES_MAX = 8
MAX_REQUESTED_DURATION_SECONDS = 600.0

SEED_MAX = 2**63 - 1

MAX_PROMPT_CHARS = 20_000
MAX_TEXT_FILE_BYTES = 256 * 1024
MAX_JOB_JSON_BYTES = 512 * 1024
MAX_RESULT_JSON_BYTES = 512 * 1024
MAX_MANIFEST_JSON_BYTES = 5 * 1024 * 1024

JOB_PACK_MAX_ENTRIES = 1000
JOB_PACK_MAX_UNCOMPRESSED_BYTES = 10 * 1024 * 1024
RESULT_PACK_MAX_ENTRIES = 256
RESULT_PACK_MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
RESULT_PACK_MAX_AUDIO_MEMBER_BYTES = 512 * 1024 * 1024
RESULT_PACK_MAX_MANIFEST_BYTES = MAX_MANIFEST_JSON_BYTES
