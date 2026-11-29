from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

MODEL_NAME = "Helsinki-NLP/opus-mt-ar-en"

# Downloads the model (~300 MB) the first time you run it
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
model = AutoModelForSeq2SeqLM.from_pretrained(MODEL_NAME)

arabic_text = "الحمد لله، صلاة الجماعة واجبة على الرجال القادرين في أصح قولي العلماء."

inputs = tokenizer(arabic_text, return_tensors="pt", truncation=True, max_length=512)
output_ids = model.generate(**inputs, max_length=512)
english_text = tokenizer.decode(output_ids[0], skip_special_tokens=True)

print("English translation:")
print(english_text)