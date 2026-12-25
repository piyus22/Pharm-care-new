# Skills behind piyus22.github.io

Each folder is one skill. To use them in Claude Code, copy the folders you want into `~/.claude/skills/`.

## Used

| Skill | By | What it did |
|---|---|---|
| frontend-design | Anthropic | Guided the look of the first mockups, before the porcelain design |
| emil-design-eng | Emil Kowalski | How the contact links look, press, lift and confirm a copy |
| hallmark | Nutlope | Icon rules for the contact links: one style, one color, real brand marks |
| gsap-core, gsap-scrolltrigger | GreenSock | Scroll motion in the first version of the porcelain site |
| lenis-smooth-scroll | menervatripolska | Smooth scrolling in the first version of the porcelain site |

The live site no longer uses GSAP or Lenis. It runs on its own small script, to make the helix load and move more smoothly.

## Set up, but with no record of a specific use

taste-skill (looked at for the contact links), unslop, the other Emil Kowalski and GSAP skills, and four from claude-code-templates: interactive-portfolio, premium-web-design, scroll-experience and 3d-web-experience. `setup-skills.sh` in the project files installs the main ones.

## Not skills

- three.js is the code library that draws the DNA helix.
- vanta.js is a code library that made the fog in the Data mountains mockup.
- Lucide and Simple Icons supplied the contact icons.

## Sources and licenses

- https://github.com/anthropics/claude-plugins-official (license in the folder)
- https://github.com/emilkowalski/skills (MIT)
- https://github.com/Nutlope/hallmark (MIT)
- https://github.com/greensock/gsap-skills (MIT)
- https://github.com/menervatripolska/awwwards-lenis-smooth-scroll-skill (no license file found, so don't republish it)
