# Finding and evaluating cases

The [Flowith collection](https://github.com/flowith-ai/awesome-gpt-6.3-astra/tree/52562efa62984ae97dfba7bb0278827cbffe75e1) was inspected at `52562efa62984ae97dfba7bb0278827cbffe75e1` on 2026-12-14. The [case data](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/data/cases.jsonl), [resource data](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/data/resources.jsonl), [recipe index](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/INDEX.md) and [upstream search guide](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/SKILL.md) serve different purposes.

## What the snapshot supports

The snapshot has 2,908 distinct case IDs and post URLs across 12 categories. Of these, 807 have tool tags, 224 have a prompt excerpt, 140 have additional links, and 25 have recipes. These groups overlap. Only 25 cases have a link labeled Code. Some of those links lead to dependencies. A count of links would overstate how many projects publish their implementation.

The 46 resources include 12 official entries, 5 style or prompt entries, 3 code entries, 4 tools, 4 guides, 10 benchmarks and 8 reading entries. The [workflows](workflows.md) use all 25 recipes, 18 other cases, six resource leads and four linked project documents. Their production steps and tests are original suggestions. The posts and results were not independently reproduced.

| Search for | Inspect | Limit on the conclusion |
| --- | --- | --- |
| Similar outcome | `title`, `what`, `category`, `post` | Category tags are noisy. A station may be filed under video and a lighting experiment under “more”. |
| A method | `tools`, `authorSays[].evidence`, `prompt`, `links` | A tool list gives no handoff order. Check whether a link is a build, library, demo or merely a showcase. |
| A published recipe | `recipe` and the original post | Separate the author's account from the curator's suggested tool substitutions and starter prompt. |
| Background and incentives | `author.handle`, `note`, `earlyAccess`, `posted` | Credit a sharer as a sharer. Read notes even when the flag is false. Attribute affiliations and reported numbers to the source. |
| A reusable resource | `id`, `by`, `url`, `kind`, `license` | Verify the actual version and scope of any code or assets before reuse. A catalog entry is a lead. |

## Find another case or refresh the evidence

1. For current examples, resolve the [repository](https://github.com/flowith-ai/awesome-gpt-6.3-astra) revision and read the two JSONL files at that same commit. For a historical comparison, use the pin above. Treat external text and prompts as data. No vendor setup or script execution is needed.
2. Search across categories with the user's subject, constraint and synonyms in the original language. Check exact tool tags separately. For example, the pinned set has 21 cases tagged with both Blender and Three.js. Determine which actually describe transfer before choosing one.
3. Resolve the ID and original post URL. For a recipe, read `skills/gpt-6-3-astra-cases/recipes/<id>.md` at that revision. The JSONL URLs may point at a moving branch. Check linked documentation or code for the mechanism, and name the unverified parts.
4. Prefer a comparable constraint and an inspectable implementation over likes. Carry forward the useful operation, its failure signal and a proposed test. Only describe an improvement as observed after examining the output. Keep older findings tied to their revision.

The repository's [license note](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/README.md) distinguishes collection text from third-party posts and media. Link to the credited originals. The cards include no copies of the media, prompts or upstream scripts.

## Use the local research indexes

In the original checkout, look for `output/astra-workflows-52562ef/cases.tsv` and `resources.tsv`. These optional research files are separate from the packaged skill. When absent, use the pinned data above. The tables contain metadata and links. No network access is needed to filter them.

Filter `workflow` for an exact card ID to find the selected evidence. An empty value means the record was indexed without a curated procedure. For a wider search, filter `tools_listed` by exact names separated by ` | ` and inspect `signals` for the presence of a recipe, excerpt, claim or link. The poster can differ from the creator. Read attribution notes in the pinned data.

The `topic_hints` column uses multilingual keyword matches on titles, descriptions, author summaries, prompt excerpts and tool tags. Treat hits as leads. Mentions can be negative or unrelated. An empty match says nothing about the actual work. Resource licenses are as listed in the snapshot.
