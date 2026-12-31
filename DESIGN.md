# How gitd-web works

One process, started by hand, by `gitd web` or by a service manager. It keeps no state and writes nothing: each page is
made from what git and gitd say at that moment.

## Where things come from

- `git.blood` runs the installed git on `<root>/repos/<name>.git`, which gitd documents as readable with stock git. Never
  a command that writes, also not one that writes objects, such as `merge-tree`.
- `gitd.blood` runs `gitd repos|worker ps|sync status|swarm status --json`. Only `repos` is needed; without the others a
  page leaves out what they would tell.
- Check results are read from the branches `agent/<machine>/_results` with one `git grep`, as asking
  `gitd result list` for every branch would start a process for each. The place of a result counts, not its contents:
  a machine can write only below its own name.

## A request

`serve.blood` runs `http`'s server with a pool of workers, as pages wait for git. A request

1. must name a host we know (`localhost`, or one given with `--host`), or a web page could point its own name at 127.0.0.1
   and read along. For a `--host` name with `--user`s, `Tailscale-User-Login` must be one of them. `tailscale serve`
   removes such a header from what it is sent. It passes on whatever name its caller claims, though, so a request that
   came through a proxy (it has `X-Forwarded-For` or the like) is never taken for a local one. A local account could
   forge all this, but can ask as `localhost` anyway.
2. is split by `url.blood`: `/REPO`, `/REPO/-/branch|commit/REF`, `/REPO/-/log|files|raw/REF/PATH`. `/` in a ref is
   written `~`, which no ref can contain. The path comes last and unchanged, so relative links in Markdown work. A picture
   in Markdown asks for the address of its page; `Sec-Fetch-Dest: image` tells that apart.
3. has the repository's name looked up in `gitd repos`, and its ref and path checked before git sees them. Refs are passed
   as `refs/heads/...` or as an id made of hex digits, so none can pass for an option or an expression.
4. gets an `ETag` of its contents, so a page that is watched is only sent when it changed. Times are therefore sent in
   UTC and turned into "3 minutes ago" by `live.js`.

A trap in Blood ends the process. Everything that depends on a request or a repository uses operations that cannot trap,
and the `garbage` case asks for 1500 odd addresses.

## Untrusted contents

- Anybody who can push can write commits that git itself never would, and git ends its list at the first one it cannot
  read. So `for-each-ref` only gives names, ids and sizes, and what a list shows of a commit is read from the object as it
  is (`cat-file --batch`), without the large ones. A bad commit costs its own row, not the others'.
- A full id always means that object. A branch or tag called like it, or a pushed `refs/replace/`, does not count.
- git runs without the user's and the system's settings, and never runs a configured diff, filter, pager or hook.

- `Html.text` and `esc` are the only way for text into a page. `Html.raw` takes our own markup, addresses from `web.url`,
  numbers, and the output of `md`, which escapes HTML and drops links that are not relative, web or mail.
- The Content-Security-Policy allows only our own style, script and pictures: no inline scripts or styles. `raw` files are
  sent as text, as a download or as a picture, in a sandbox.
- A few kB of Markdown can stand for gigabytes of HTML. `gitd-web --markdown`, started for each file, converts it with
  500 MB of memory, 5 seconds and 2 MB of output. A file that needs more is shown as text.
- Commands offered for pasting are quoted for the shell, and name the commit that was shown.

## Limits

git gets 20 seconds per command, which is also how long stopping can take. 16 MB of lists, 2 MB of patch and 20,000 of its
lines, Markdown up to 200 kB, files up to 2 MB as text and 30 MB raw, pages up to 50 MB. 48 requests at a time; more are told to come back.
