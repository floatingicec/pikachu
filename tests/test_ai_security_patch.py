
import re
import os

VALIDATION_REGEX = re.compile(r"^[a-zA-Z0-9\s.,!?-]{1,500}$")

def is_input_valid(text: str) -> bool:
    return bool(VALIDATION_REGEX.match(text))

# Test Cases
test_inputs = [
    ("Normal prompt", True),
    ("Prompt with punctuation!?", True),
    ("<script>alert(1)</script>", False),
    ("Drop table;", False),
    ("A" * 501, False),
    ("", False),
]

for text, expected in test_inputs:
    result = is_input_valid(text)
    assert result == expected, f"Failed: {text}, expected {expected}, got {result}"
    print(f"Passed: {text} -> {result}")

user_identity = os.getenv("USER_IDENTITY", "PM Carson")
print(f"User Identity: {user_identity}")
