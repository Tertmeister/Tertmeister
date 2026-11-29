# YouTube Agent Skill (the `yt-*` skills)

Source: https://github.com/Jakeschincariol/youtube-agent-skill at commit a2feb21 (2026-09-16), MIT licence
(below). The eleven `yt-*` folders here are copies of that commit's `skills/`, read line by line before install:
instruction files plus six standard-library Python tools that only read their input and print. No hooks,
connectors, network access or publishing; every skill ends by asking "ship it, or change it?".

Commands: `/yt-script` `/yt-package` `/yt-seo` `/yt-comment` `/yt-plan` `/yt-shorts` `/yt-retention`
`/yt-viral` `/yt-edit` `/yt-chapters` `/yt-audit`. Tools, e.g.
`python3 .claude/skills/yt-script/hookscore.py --hook "..."` or `python3 .claude/skills/yt-package/title.py --title "..."`.

Local change: step 1 of "Before you write" in yt-script, yt-package, yt-comment, yt-plan, yt-seo and yt-audit
points at this repo's voice profiles (`.claude/youtube/voice-songs.md`, `.claude/youtube/voice-bestiary.md`),
with `CLAUDE.md` first, instead of only `~/.claude/youtube/voice.md`.

To update: clone the repository again, read the diff against a2feb21, copy the folders, re-apply the change.

## Licence

MIT License

Copyright (c) 2026 Jake Schincariol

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
