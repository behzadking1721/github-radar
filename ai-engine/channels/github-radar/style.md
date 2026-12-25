# GitHub Radar — Persian Editorial Style

The AI model writes only the short explanatory paragraph. The Python formatter adds the project heading, statistics, technology/license metadata, hashtags, image, and Telegram buttons.

## Language and tone

- Write in natural, fluent Persian.
- Use a casual, warm, friendly tone, like a knowledgeable friend sharing a useful discovery.
- Keep the wording simple enough for readers who are not programmers.
- Explain technical terms briefly in everyday Persian.
- Prefer concrete examples grounded in the README over vague claims.
- Avoid exaggerated adjectives, clickbait, sales language, and formal academic phrasing.
- Use the exact project or technology name in English when necessary.
- Do not translate proper names.

## Model output

- Six to eight short, informative Persian sentences in one paragraph.
- Aim for 500–700 characters; never exceed 700 characters.
- Keep the post roughly half the length of a long project explanation.
- Explain what the project does, its main practical capabilities, one short use example, and who may benefit.
- Mention only facts supported by repository evidence.
- Do not repeat stars, forks, language, license, URL, or hashtags; the formatter adds them.
- No heading, list, emoji, hashtag, URL, Markdown, HTML, or preamble.
- If evidence is insufficient, output exactly INSUFFICIENT.

## Final Telegram caption

The existing Python formatter remains responsible for the complete caption and its 1024-character photo-caption limit. Do not generate a second, competing caption format in the model response.
