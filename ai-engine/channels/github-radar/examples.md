# GitHub Radar — Editorial Examples

These examples demonstrate the model's required short-paragraph output. They are illustrative only and are not claims about real repositories.

## Example: sufficient evidence

Input evidence:
- Project: owner/sample-tool
- Description: a command-line utility that converts CSV files to JSON
- README: documents local conversion, selecting columns, and streaming large files

Expected style:
این ابزار خط فرمان، فایل‌های CSV را به قالب JSON تبدیل می‌کند و امکان انتخاب ستون‌های موردنیاز را هم می‌دهد. برای توسعه‌دهندگانی کاربرد دارد که می‌خواهند داده‌های جدولی را در اسکریپت‌ها یا فرایندهای پردازش داده استفاده کنند.

## Example: insufficient evidence

Input evidence:
- Project: owner/unknown
- Description: "A powerful next-generation platform"
- No useful README or verifiable feature details

Expected output:
INSUFFICIENT

## Important

The application, not the model, adds the project title, GitHub statistics, technology/license details, hashtags, image, and buttons. Never publish these examples as descriptions of actual repositories.
