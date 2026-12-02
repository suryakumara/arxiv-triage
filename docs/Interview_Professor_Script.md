# Stakeholder Interview: Project 1 (arXiv Literature Triage)

**Source:** `Interview prof.m4a` (≈ 7 min 18 s)
**Speakers:** Professor (stakeholder), Interviewer (student)

> Transcribed automatically, then lightly cleaned (fillers removed, obvious speech-recognition errors fixed, e.g. "RCAPI" → "arXiv API", "baggy nation" → "pagination"). Speakers were assigned from context. Parts the recording does not make clear are marked **[unclear]**.

---

## 1. Users & Scope

**Interviewer:** Who will use the system? Is it just you, or also students around the lab?

**Professor:** Anybody who is in research.

**Interviewer:** Is it fine to work with sample paper data, so no real arXiv API or real PDF downloads, with a "fetch new papers" action triggered on demand?

**Professor:** Sample paper data? No, we use an API. For example, we just use arXiv. Just download from arXiv, across all the different archives: maths, whatever, science, physics.

**Interviewer:** Which features are definitely out of scope? For example full-text search, AI summaries, email or chat digests, or user login?

**Professor:** We don't need all this.

**Interviewer:** Okay.

## 2. Research Topics

**Interviewer:** What defines a research topic? Is it only the keywords, or also the arXiv categories?

**Professor:** All of them.

**Interviewer:** All of them. Okay. Can a user have multiple topics? And can a topic be edited, paused, or deleted?

**Professor:** The topic is used one time. When I want to download a set of files on this topic, you go and search arXiv and then download all these files. But of course, before you download, you have to make sure you're not going to download 10,000 files. So you need a hard limit, maybe 20 or 30 files per download. Okay?

**Interviewer:** Okay.

**Professor:** You can resume later to download the rest. But at any one time you just download 20, 20, 20, 20, 20. Okay?

**Interviewer:** Okay. But can the topic later be deleted?

**Professor:** No. The topic is not stored.

**Interviewer:** Okay. So it isn't saved?

**Professor:** No. The topic is a key. You key in the topic, then it downloads for that topic. It doesn't have to store the topic. It downloads into a folder structure: one folder per research topic.

**Interviewer:** Okay.

**Professor:** But not only the research topic. It must also accept a title: topic and title. So you can search by the exact title, or by a title that matches some of the words. So it's a search function as well.

## 3. Search Limit & Pagination

**Interviewer:** I guess arXiv supports this search function? So we limit it to 20 papers in one search, right?

**Professor:** Yeah.

**Interviewer:** How many papers, then? Should we ask the user how many to download?

**Professor:** [unclear]

**Interviewer:** I guess this is like pagination, right?

**Professor:** Yeah. Pagination, or at least… that one is up to you. In fact, I was just thinking you don't even need to download the [full paper]. The title: if you can download the titles, it's okay. You download 20, 20, 20, 20, 20.

**Interviewer:** Okay.

## 4. Paper Information & Deduplication

**Interviewer:** What information must be shown for each paper? The title, authors, abstract, arXiv ID, category, date, or something else?

**Professor:** Yeah. The most important is the title. The other things, I think, are more optional.

**Interviewer:** If the same paper matches two topics, should it appear once, or once per topic?

**Professor:** What?

**Interviewer:** If the same paper matches two topics, how should it be held in the…

**Professor:** No, the topic doesn't matter. We never save the topic. You can type it again and get it back. Same list or a different list is okay.

**Interviewer:** Is deduplication by arXiv ID enough, or should it also use a normalized title? And if a paper gets a new version, for example version 1 becomes version 2, is it the same paper or not?

**Professor:** We don't really know which version. We just display all the versions. If the title matches, we display it. Very simple.

**Interviewer:** So it becomes a new paper?

**Professor:** Yeah. New or old doesn't matter. We just download it.

## 5. Relevance Scoring & Threshold

**Interviewer:** How should relevance be calculated? Deterministic keyword matches in the title and abstract, with title matches worth more, rather than an AI score?

**Professor:** I think you can do a very simple relevance. Just match the number of words.

**Interviewer:** Just match the…?

**Professor:** The number of words, without doing AI embeddings and stuff. Just match the words. You *can* do embeddings, but it's not required; it's optional.

**Interviewer:** What is the threshold value? Is it global or per topic? Can the user change it?

**Professor:** [unclear: no clear answer in the recording]

## 6. Reading Queue Lifecycle

**Interviewer:** Can you tell us what happens to a paper from when it appears until you're done with it? What exactly does "triage" mean, and what triggers it: the system after scoring, or manually? And can the user change the status manually? For example, from Discovered to Triaged, then Downloaded and Annotated.

**Professor:** I think the triage is to decide which dataset to download. So if you have one dataset, we don't need to do that. We don't need to go and check and see. For me, it's just to download the files and put them in order. That's all.

**Professor:** [unclear] …with the title or topic.

**Professor:** Okay, I think it's okay already. You can roughly get the idea.

## 7. Priorities & Interface

**Interviewer:** Which four tasks do you do most often or care about most? Managing topics, triage, downloading PDFs, or exporting BibTeX?

**Professor:** Say again?

**Interviewer:** [repeats the question]

**Professor:** Download. We want to download the files. One of the things we want to do is: we give you a list, copied and pasted from the reference section of a paper, and you go and download every one. That's all. That's the main function. That's all we want.

**Interviewer:** And after the papers are downloaded, how should they be sorted: by score, date, status, or topic?

**Professor:** That's up to you. If you can let the user choose, do it. If not, just use alphabetical order.

**Interviewer:** Okay. Thank you.

**Professor:** Thank you.

---

## Summary of Findings

| # | Area | What the professor said | Design implication |
|---|---|---|---|
| 1 | Users & scope | Anyone doing research. Must use the **real arXiv API** (all archives: CS, maths, physics, …), not sample data. Full-text search, AI summaries, email/chat digests and login are **out of scope**. | Single-user tool, no auth. Sample data only for tests/demo. |
| 2 | Research topics | A topic = **keywords + arXiv categories**, and the user can also search by **title** (exact or partial words). Topics are **not stored**; they are typed in each time. Downloads go into **one folder per topic**. | No topic CRUD. A search query object (keywords, categories, title) replaces a persisted `ResearchTopic`. |
| 3 | Papers & deduplication | **Title is the key field**; authors, abstract, date, etc. are optional. The same paper under two topics is fine. **No version deduplication**: show all versions. | Minimal `ArxivPaper` (title required). Dedup at most by exact arXiv ID within one result list. |
| 4 | Relevance scoring | **Simple word-match count.** Embeddings optional. Threshold value: **not answered** [unclear]. | Keep the keyword-count `RelevanceScorer`; threshold is our decision (configurable). |
| 5 | Reading lifecycle | Triage is just choosing **which papers to download**; no manual checking needed. Main goal: download the files and keep them in order. | Simplify the state machine (e.g. DISCOVERED → SELECTED → DOWNLOADED); annotation is low priority. |
| 6 | Download limit | **Hard limit of 20–30 papers per search/batch**, never thousands. The user can **resume** to get the next batch (20, 20, 20…). Pagination is up to us. | Invariant: batch size ≤ limit; paginated "load next 20". No daily quota needed. |
| 7 | Annotation & BibTeX | **Not discussed** in the interview. | Our decision: keep as optional features. |
| 8 | Priorities & UI | **#1 feature: paste a list of references** (from a paper's reference section) and **download every one**. Sorting is up to us; if no choice is offered, **alphabetical**. | Add a "bulk download from reference list" use case. Sort options with alphabetical as the default. |

**Open questions to follow up:** threshold value; whether annotation/BibTeX are still required; how to handle references that are not on arXiv.
