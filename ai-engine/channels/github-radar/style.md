# GitHub Radar — Persian Editorial Style

The AI model writes only the short explanatory paragraph. The Python formatter adds the project heading, statistics, technology/license metadata, hashtags, image, and Telegram buttons.

## Language and tone

- Write in natural, fluent Persian.
- Use a professional, friendly, informative tone.
- Explain technical terms briefly in everyday Persian. Prefer concrete examples grounded in the README over vague claims.
- Keep sentences short, clear, and readable on a phone, but provide enough detail for a reader to understand the project without opening the README.
- Avoid exaggerated adjectives, clickbait, and marketing language.
- Use the exact project or technology name in English when necessary.
- Do not translate proper names.

## Model output

- Four to six informative Persian sentences in one paragraph.
- Aim for 450–650 characters; never exceed 650 characters.
- Explain what the project is, what problem it solves, how its main features work in practice, and who can benefit.
- Mention only facts supported by the supplied repository data.
- No heading, list, emoji, hashtag, URL, Markdown, HTML, or preamble.
- If evidence is insufficient, output exactly INSUFFICIENT.

## Final Telegram caption

The existing Python formatter remains responsible for the complete caption and its 1024-character photo-caption limit. Do not generate a second, competing caption format in the model response.
