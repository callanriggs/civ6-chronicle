# Third-party notices

## Civ6EGRM

Parts of `src/civ6chronicle/save/` (main-block decompression, tile record layout,
city register, diplomacy and war records, civ/leader header keys) are ported from
[Civ6EGRM](https://github.com/SamuelH91/Civ6EGRM). Each ported module says so in
its docstring.

```
MIT License

Copyright (c) 2020 SamuelH91

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## civ6save-editing

[civ6save-editing](https://github.com/lucienmaloney/civ6save-editing) by lucienmaloney
documented the save container and its chunked zlib compression. Used as a reference;
no code copied.

## Civilization VI game data

`src/civ6chronicle/data/lookups.json` holds type names, hashes and English display
names derived from *Sid Meier's Civilization VI* game files (© Firaxis Games /
2K). It is regenerated from a local install by `scripts/build_lookups.py`. This
project is not affiliated with or endorsed by Firaxis Games or 2K.
