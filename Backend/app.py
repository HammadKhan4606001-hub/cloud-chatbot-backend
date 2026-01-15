from flask import Flask, request, jsonify
from flask_cors import CORS
from chatbot import process_query

app = Flask(__name__)
CORS(app)  # frontend se requests allow karne ke liye

# --------------------------
# 1. Test route
# --------------------------
@app.route('/')
def home():
    return "<h2>AdventureWorks NLP Chatbot is running!</h2>"

# --------------------------
# 2. Chatbot query route
# --------------------------
@app.route('/ask', methods=['POST'])
def ask():
    data = request.get_json()
    user_input = data.get("question", "")

    if not user_input:
        return jsonify({"error": "Question missing"}), 400

    result = process_query(user_input)
    return jsonify(result)

if __name__ == "__main__":
    app.run(debug=True)
