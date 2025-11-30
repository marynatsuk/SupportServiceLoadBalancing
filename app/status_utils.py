from flask import request, redirect, url_for, flash, render_template
from datetime import datetime
import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

# --- Багатокласовий класифікатор ---
expert_model_path = "app/my_final_model" 
tokenizer_expert = AutoTokenizer.from_pretrained(expert_model_path)
model_expert = AutoModelForSequenceClassification.from_pretrained(expert_model_path)

# --- Бінарний класифікатор ---
binary_model_path = "app/binary_goalkeeper_model" # 💡 Шлях до бінарної моделі
tokenizer_bin = AutoTokenizer.from_pretrained(binary_model_path)
model_bin = AutoModelForSequenceClassification.from_pretrained(binary_model_path)

# --- Налаштування пристрою ---
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
model_expert = model_expert.to(device)
model_bin = model_bin.to(device)
model_expert.eval()
model_bin.eval()

# --- Мапа класів для мультикласового класифікатора---
label_map_expert = {
    0: "Network issues",
    1: "Software Management",
    2: "Account Management",
    3: "Password issues",
    4: "Security incidents",
    5: "File and Storage management",
    6: "Application Management"
}


def predict_binary(text):
    inputs = tokenizer_bin(text, return_tensors="pt", truncation=True, padding=True).to(device)
    with torch.no_grad():
        outputs = model_bin(**inputs)
    logits = outputs.logits
    probs = torch.softmax(logits, dim=1)
    predicted_class_id = torch.argmax(probs, dim=1).item()
    confidence = probs[0][predicted_class_id].item()
    return predicted_class_id, confidence

def predict_expert(text):
    inputs = tokenizer_expert(text, return_tensors="pt", truncation=True, padding=True).to(device)
    with torch.no_grad():
        outputs = model_expert(**inputs)
    logits = outputs.logits
    probs = torch.softmax(logits, dim=1)
    predicted_class_id = torch.argmax(probs, dim=1).item()
    predicted_label = label_map_expert[predicted_class_id]
    confidence = probs[0][predicted_class_id].item()
    return predicted_class_id, predicted_label, confidence

