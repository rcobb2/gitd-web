# gitd-web

Shows the repositories of a [gitd](https://github.com/rcobb2/gitd) server in a browser: which agents are at work, what
each branch would change, what its checks said and what waits for a merge. It only reads.
Written in [Blood](https://github.com/anomalyco/blood).

```sh
gitd web            # then open http://localhost:9480/
```

![A repository with agents at work](docs/repo.png)

> **Status: young.** It has a test suite but little real use, and Blood itself is pre-alpha.

## Install

You need Linux, `git` 2.41 or newer, a [gitd](https://github.com/rcobb2/gitd) keeper on the same machine, and Blood 0.0.25.

```sh
blood build -o gitd-web && mv gitd-web ~/.local/bin/     # anywhere on your PATH
gitd web --help                                          # gitd finds it by its name
```

## What it shows

- **The front page:** every repository with the last change to its default branch, all agents, running swarms (with
  [gitd-swarm](https://github.com/rcobb2/gitd-swarm)), and whether the other keepers are in touch.
- **A repository:** branches that wait for a merge, those with work the default branch lacks, and the finished ones.
- **A branch:** its commits and the whole change it would bring, with the `gitd land` command for exactly that.
- **Files and history** of any branch, tag or commit, with rendered Markdown and coloured code.

Pages that can change refresh themselves every few seconds while you look at them. They work without JavaScript too.

## Who can see it

It listens on 127.0.0.1 only, so every account on the machine can see every repository, as with gitd itself.
For your other devices, put [Tailscale](https://tailscale.com) in front and name yourself:

```sh
gitd web --host box.your-tailnet.ts.net --user you@example.com
sudo tailscale serve --bg --https=9480 9480      # https://box.your-tailnet.ts.net:9480/
```

Under that name only the `--user`s get in. Without `--user`, whoever your tailnet policy lets reach the port does.
Another proxy works as well, but has to check who asks by itself: use `--host` without `--user`.

Agents write what these pages show, so nothing from a repository is trusted: it cannot run scripts, load anything from
elsewhere or pass for part of the page. Characters that cannot be seen or that reorder text are written out, such as
`[U+202E]`, unless a script or an emoji needs them there.

## Limits

- Very large changes and files are cut off, and the page says so.
- Files whose names are not UTF-8 are listed but cannot be opened.
- There is no search, and nothing can be changed from here.

## Working on it

`DESIGN.md` describes how it works. `./test.sh path/to/gitd` runs the tests, some of which need `chromium` or
`gitd-swarm` and are skipped without.

This code was written with AI assistance. MIT licensed.
