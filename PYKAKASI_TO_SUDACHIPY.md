# Migration from pykakasi to sudachipy

## Summary

Successfully replaced `pykakasi` with `sudachipy` for Japanese text processing in `engine.py`.

## Changes Made

### 1. engine.py

**Old implementation:**
```python
import pykakasi
kks = pykakasi.kakasi()

# In get_parsed_str():
hira = " ".join(["".join([y['hira'] for y in kks.convert(str(x))]) for x in tagger(text)])
```

**New implementation:**
```python
from sudachipy import tokenizer, dictionary
import jaconv

tokenizer_obj = dictionary.Dictionary().create()

# In get_parsed_str():
morphemes = tokenizer_obj.tokenize(text)
hira = " ".join([jaconv.kata2hira(m.reading_form()) for m in morphemes])
```

### 2. requirements.txt

**Removed:**
- `pykakasi==2.3.0`

**Added:**
- `sudachipy==0.6.8`
- `sudachidict-core==20231222`

## Why sudachipy?

1. **Better maintained**: sudachipy is actively developed and maintained
2. **More accurate**: Uses a comprehensive dictionary from Sudachi project
3. **Better performance**: Written in Rust with Python bindings
4. **Industry standard**: Used by major Japanese NLP projects

## How It Works

1. **sudachipy** tokenizes the Japanese text into morphemes
2. `reading_form()` returns the reading in katakana
3. **jaconv** converts katakana to hiragana

## Testing

Tested with sample text: `今日は良い天気です`

Results:
- Katakana: `キョウ ハ ヨイ テンキ デス`
- Hiragana: `きょう は よい てんき です`
- Wakati: `今日 は 良い 天気 です`

✅ All tests passed successfully!

## Installation

To install the new dependencies:

```bash
source /home/dahn/CS/jpyvocab/vvv/bin/activate
pip install sudachipy sudachidict-core
```

## Notes

- `jaconv` was already in requirements (used for other conversions)
- The change is transparent to the rest of the codebase
- `get_parsed_str()` function signature remains unchanged
- Output format is identical to the old implementation
