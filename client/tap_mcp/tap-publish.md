---
description: Summarize this session and publish it to the team knowledge base
---

Summarize the work done in this session for the team knowledge base.

1. Draft an entry: a short **title**, a **summary** (what was done and why, 3-8 sentences),
   the **decision** and its rationale if there was one, the **repo**, the main **files**
   touched, and a few **tags**.
2. Leave out secrets, credentials, tokens, customer data and personal information. Describe
   them in words instead of quoting them.
3. Call `list_people` if the user wants to share with specific people or groups.
4. Show me the draft and the proposed visibility (default `private`; `team` = everyone;
   `shared` = chosen people/groups). Wait for my approval or edits.
5. Only after I approve, call `publish_summary`. Report the entry id.

$ARGUMENTS
