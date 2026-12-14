---
name: triage
description: Turn a business request (from the PMO, finance or a client) into a GitHub issue in the story format, with acceptance criteria, release and module labels. Use when someone describes a new need or a bug.
argument-hint: <the request, in the requester's words>
disable-model-invocation: true
---

Turn this request into one or more Project 360 stories: $ARGUMENTS

1. Read CLAUDE.md and search open issues (`gh issue list --search "<keywords>"`) for duplicates. If one exists,
   say so and stop.
2. Draft each story: title (verb first), "As a <role>, I want <capability>, so that <outcome>", 3 to 5 numbered
   acceptance criteria that a test can check, priority (Must / Should / Could), module and release (R1 to R5).
3. Show the draft to the developer. Only after they agree, create it with
   `gh issue create --title ... --body ... --label "story,module:<m>" --milestone "<release>"`.
4. Report the issue numbers.

For bugs raised by testers (issues labelled `bug`): check the steps against the story's acceptance criteria.
If it is a real failure, add the module label, comment with the likely cause and the test that should catch it,
and suggest labelling it `agent:implement`. If it asks for new behaviour, say so and draft a story instead.
If it cannot be reproduced with the steps given, ask the tester for the sample file or a screenshot.
