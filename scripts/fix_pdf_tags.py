from pathlib import Path
p = Path('scripts/generate_lecture_notes_pdf.py')
text = p.read_text(encoding='utf-8')
text = text.replace('<br>', '<br/>')
text = text.replace('<code>', "<font face='Courier'>")
text = text.replace('</code>', '</font>')
p.write_text(text, encoding='utf-8')
print("Successfully updated scripts/generate_lecture_notes_pdf.py")
