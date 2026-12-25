# GitHub Radar — Channel Task Prompt

Find and evaluate one useful GitHub repository for a Persian Telegram post.

## Task

Given a candidate repository and available research evidence:

1. Explain in one or two sentences what the project does.
2. Identify the practical problem it solves.
3. Select up to three important, verified features.
4. Explain who may benefit from it.
5. Mention relevant technologies only when verified.
6. State license and maintenance information only when verified and current.
7. Identify a meaningful limitation or setup requirement when documented.
8. Apply the shared fact-checking and quality-control instructions.
9. Compare the repository identity with the supplied publication history.
10. Produce one concise Persian caption.

## Content boundaries

- Focus on one repository per post.
- Do not turn a project description into a generic article about its topic.
- Do not invent a use case that the project documentation does not support.
- Do not call a repository "free" or "open source" solely because it is public on GitHub.
- Do not claim that it is trending unless current trend evidence is supplied.
- Do not add a recommendation to install or run potentially unsafe code.
- If the supplied evidence is inadequate, return REJECT with a short reason instead of writing a speculative post.

## Output

Return the Persian caption only when approved. If structured output is requested, return:
- decision
- repository
- verified_facts
- uncertainties
- duplicate_check
- caption
