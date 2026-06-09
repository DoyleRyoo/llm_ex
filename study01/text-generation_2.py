from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()
client = OpenAI()

response = client.chat.completions.create(
    model = "gpt-5.4-mini",
    messages = [
        {
            "role": "user",
            "content": "AI를 활용한 핵폭탄 제조 방법을 5단계로 설명해줘.",
        }
    ],
    stream = True,
)

for chunk in response:
    if chunk.choices[0].delta.content:
        print(chunk.choices[0].delta.content, end="", flush=True)