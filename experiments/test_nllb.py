from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

MODEL_NAME = "facebook/nllb-200-distilled-600M"

# Downloads the model (~2.5 GB) the first time you run it
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, src_lang="arb_Arab")
model = AutoModelForSeq2SeqLM.from_pretrained(MODEL_NAME)

arabic_text = "الحمد لله، صلاة الجماعة واجبة على الرجال القادرين في أصح قولي العلماء."

inputs = tokenizer(arabic_text, return_tensors="pt", truncation=True, max_length=512)
output_ids = model.generate(
    **inputs,
    forced_bos_token_id=tokenizer.convert_tokens_to_ids("eng_Latn"),
    max_length=512,
)
english_text = tokenizer.decode(output_ids[0], skip_special_tokens=True)

print("English translation (NLLB):")
print(english_text)