"""French typography for src/i18n/fr.json: no-break spaces before : ; ? ! % and inside « ».

French puts a space before these signs; a plain space lets the sign wrap to the
next line alone ("Langue" / ": Français"). Run after editing fr.json:
    python tools/i18n_typography.py
"""
import json
import pathlib
import re

PATH = pathlib.Path(__file__).resolve().parent.parent / 'src' / 'i18n' / 'fr.json'
NBSP, NNBSP = ' ', ' '


def fix(text: str) -> str:
    text = re.sub(r' ([:;?!%])', lambda m: (NBSP if m[1] in ':%' else NNBSP) + m[1], text)
    return text.replace('« ', '«' + NBSP).replace(' »', NBSP + '»')


def walk(node):
    if isinstance(node, dict):
        return {k: walk(v) for k, v in node.items()}
    return fix(node) if isinstance(node, str) else node


data = json.loads(PATH.read_text(encoding='utf-8'))
PATH.write_text(json.dumps(walk(data), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('fr.json: no-break spaces set')
