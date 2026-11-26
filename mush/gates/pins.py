"""Pin lint for gate Dockerfiles: `mush check` refuses unpinned base images and installs (SPEC: Closing the gaps).

A heuristic, not a parser: it reads FROM lines and the install commands of pip, npm and apt-get in RUN lines.
"""

from __future__ import annotations

import shlex

PIN = "@sha256:"


def logical_lines(text: str) -> list[tuple[int, str]]:
    """Dockerfile lines with backslash continuations joined; numbered by their first line."""
    out: list[tuple[int, str]] = []
    buffer, start = "", 0
    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if not buffer and (not line or line.startswith("#")):
            continue
        if not buffer:
            start = number
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        out.append((start, buffer + line))
        buffer = ""
    if buffer:
        out.append((start, buffer))
    return out


def _segments(command: str) -> list[list[str]]:
    """The simple commands of a shell line, split on && ; | and ||."""
    try:
        words = shlex.split(command, posix=True)
    except ValueError:
        words = command.split()
    out, current = [], []
    for word in words:
        if word in ("&&", "||", ";", "|"):
            out.append(current)
            current = []
        elif word.endswith(";"):
            current.append(word[:-1])
            out.append(current)
            current = []
        else:
            current.append(word)
    return [s for s in [*out, current] if s]


def _packages(words: list[str], after: str) -> list[str]:
    index = words.index(after) + 1
    return [w for w in words[index:] if not w.startswith("-")]


def lint(text: str) -> list[str]:
    errors: list[str] = []
    stages: set[str] = set()
    snapshot = "snapshot.debian.org" in text or "snapshot.ubuntu.com" in text
    for number, line in logical_lines(text):
        instruction, _, rest = line.partition(" ")
        instruction = instruction.upper()
        if instruction == "FROM":
            words = [w for w in rest.split() if not w.startswith("--")]
            image = words[0] if words else ""
            if len(words) >= 3 and words[1].lower() == "as":
                stages.add(words[2].lower())
            if image.lower() in stages or image == "scratch":
                continue
            if "$" in image:
                errors.append(f"line {number}: FROM {image} uses a variable; write the image with {PIN}<digest>")
            elif PIN not in image:
                errors.append(f"line {number}: FROM {image} is not pinned; add {PIN}<digest>")
        elif instruction == "RUN":
            for words in _segments(rest):
                tool = words[0].rsplit("/", 1)[-1]
                if tool in ("pip", "pip3") or (tool.startswith("python") and words[1:3] == ["-m", "pip"]):
                    if "install" not in words or {"-r", "--requirement", "--require-hashes"} & set(words):
                        continue
                    for package in _packages(words, "install"):
                        if "==" not in package and not package.startswith((".", "/")) and not package.endswith((".whl", ".tar.gz")):
                            errors.append(f"line {number}: pip install {package} has no version; use {package}==<version>")
                elif tool == "npm" and ("install" in words or "i" in words):
                    for package in _packages(words, "install" if "install" in words else "i"):
                        if package.count("@") < (2 if package.startswith("@") else 1):
                            errors.append(f"line {number}: npm install {package} has no version; use {package}@<version>")
                elif tool in ("apt-get", "apt") and "install" in words and not snapshot:
                    for package in _packages(words, "install"):
                        if "=" not in package:
                            errors.append(f"line {number}: apt-get install {package} has no version; pin it "
                                          f"({package}=<version>) or use a snapshot.debian.org source")
    return errors


def image_ref_error(image: str) -> str | None:
    """A gate image given by name (not a Dockerfile) must be pinned by digest."""
    return None if PIN in image else f"image {image} is not pinned; add {PIN}<digest>"


def from_images(text: str) -> list[str]:
    """The base images a Dockerfile names, for mush.lock."""
    stages: set[str] = set()
    images = []
    for _, line in logical_lines(text):
        instruction, _, rest = line.partition(" ")
        if instruction.upper() != "FROM":
            continue
        words = [w for w in rest.split() if not w.startswith("--")]
        if words and words[0].lower() not in stages and words[0] != "scratch":
            images.append(words[0])
        if len(words) >= 3 and words[1].lower() == "as":
            stages.add(words[2].lower())
    return images

