"""Shared UI APIs for the tests moved from the spike."""

import os
from mush.tomledit import BOM as TEXT_BOM, SECTIONS, block_text, digest, parse_text, read_file
from mush.ui.common import check
from mush.ui.forms import run_op
from mush.ui.prompts import prompt_info, style_info
from mush.ui.server import make_server
from mush.ui.skills import global_skills_roots, skill_dir, skill_list
from mush.ui.state import apply as apply_raw, state

BOM = TEXT_BOM.encode("utf-8")


def apply(path, section, op, name, payload, dry):
    return apply_raw(path, section, op, name, {"base": digest(path.read_bytes()), **payload}, dry)
