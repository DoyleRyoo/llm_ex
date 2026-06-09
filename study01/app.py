import streamlit as st
import requests
import json

st.title("온디바이스 챗봇: Streamlit + Ollama")

# 모델에게 항상 같이 전달할 기본 지시문입니다.
# 로컬 LLM은 학습 시점 이후의 현재 날씨, 최신 뉴스, 실시간 가격 같은 정보를 직접 알 수 없습니다.
# 그래서 현재 날씨를 묻는 경우에는 추측하지 말고 get_current_weather 도구를 호출하도록 안내합니다.
SYSTEM_PROMPT = """
너는 친절한 한국어 챗봇이다.
현재 날씨처럼 실시간 정보가 필요한 질문은 네가 알고 있는 지식으로 추측하지 말고,
반드시 등록된 도구를 사용해서 확인한 뒤 답변해라.
날씨 질문인데 도시나 지역이 빠져 있으면 먼저 어느 지역의 날씨를 원하는지 물어봐라.
"""

# Ollama Chat API에 등록할 도구 목록입니다.
# 모델은 이 스키마를 보고 "현재 날씨를 알려줘" 같은 요청에 어떤 함수를 호출해야 하는지 판단합니다.
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_current_weather",
            "description": "특정 도시나 지역의 현재 날씨를 조회합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "날씨를 조회할 도시 또는 지역 이름. 예: 서울, 부산, New York",
                    }
                },
                "required": ["location"],
            },
        },
    }
]

# 1) 대화 상태 초기화
if "messages" not in st.session_state:
    st.session_state.messages = []

# 2) 이전 대화 출력
for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.write(m["content"])

# 3) 사용자 입력
user_text = st.chat_input("메시지를 입력하세요")

def get_current_weather(location):
    # Open-Meteo는 API 키 없이 사용할 수 있는 날씨 API입니다.
    # 먼저 사용자가 입력한 도시 이름을 위도/경도로 바꾼 뒤, 그 좌표의 현재 날씨를 조회합니다.
    try:
        geo_response = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={
                "name": location,
                "count": 1,
                "language": "ko",
                "format": "json",
            },
            timeout=15,
        )
        geo_response.raise_for_status()
        geo_data = geo_response.json()

        results = geo_data.get("results", [])
        if not results:
            return f"'{location}' 위치를 찾지 못했습니다. 도시명이나 지역명을 더 구체적으로 입력해 주세요."

        place = results[0]
        latitude = place["latitude"]
        longitude = place["longitude"]
        place_name = place.get("name", location)
        country = place.get("country", "")

        weather_response = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
                "timezone": "auto",
            },
            timeout=15,
        )
        weather_response.raise_for_status()
        weather_data = weather_response.json()
        current = weather_data["current"]
        units = weather_data.get("current_units", {})

        return {
            "location": f"{place_name}, {country}".strip(", "),
            "time": current.get("time"),
            "temperature": f"{current.get('temperature_2m')}{units.get('temperature_2m', '°C')}",
            "apparent_temperature": f"{current.get('apparent_temperature')}{units.get('apparent_temperature', '°C')}",
            "humidity": f"{current.get('relative_humidity_2m')}{units.get('relative_humidity_2m', '%')}",
            "precipitation": f"{current.get('precipitation')}{units.get('precipitation', 'mm')}",
            "wind_speed": f"{current.get('wind_speed_10m')}{units.get('wind_speed_10m', 'km/h')}",
            "weather_code": current.get("weather_code"),
        }

    except requests.exceptions.RequestException as e:
        return f"날씨 정보를 가져오지 못했습니다. 네트워크 연결이나 날씨 API 상태를 확인해 주세요. 오류: {e}"
    except Exception as e:
        return f"날씨 정보를 처리하는 중 오류가 발생했습니다: {e}"

def run_tool_call(tool_call):
    # 모델이 요청한 도구 이름과 인자를 확인한 뒤, 실제 Python 함수를 실행합니다.
    function = tool_call.get("function", {})
    name = function.get("name")
    arguments = function.get("arguments", {})

    # 일부 모델은 arguments를 {"location": "서울"} 같은 딕셔너리가 아니라
    # '{"location": "서울"}' 형태의 JSON 문자열로 반환할 수 있습니다.
    # 그 경우 Python 딕셔너리로 변환해야 location 값을 꺼낼 수 있습니다.
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return f"도구 인자를 해석하지 못했습니다: {arguments}"
    if not isinstance(arguments, dict):
        return f"도구 인자 형식이 올바르지 않습니다: {arguments}"

    if name == "get_current_weather":
        location = arguments.get("location")
        if not location:
            return "날씨를 조회할 지역이 없습니다. 사용자에게 도시나 지역명을 물어보세요."
        return get_current_weather(location)

    return f"등록되지 않은 도구입니다: {name}"

def ollama_chat(messages, model="llama3.2:1b"):
    # Ollama 기본 API 주소
    url = "http://localhost:11434/api/chat"

    # 실제 대화 앞에 system 메시지를 붙입니다.
    # session_state에는 화면에 보여 줄 user/assistant 메시지만 저장하고,
    # 모델 호출 직전에 system 메시지를 추가하면 UI에는 보이지 않으면서 매번 같은 지시를 적용할 수 있습니다.
    model_messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *messages,
    ]

    payload = {
        "model": model,
        "messages": model_messages,
        "stream": False,
        "tools": TOOLS,
    }

    try:
        r = requests.post(url, json=payload, timeout=120)

        # HTTP 오류가 발생했을 때 원인을 화면에 출력
        if r.status_code != 200:
            return f"Ollama 오류: {r.status_code}\n\n{r.text}"

        first_message = r.json()["message"]
        tool_calls = first_message.get("tool_calls", [])

        # 모델이 도구 호출을 요청하지 않았다면 일반 답변을 그대로 반환합니다.
        if not tool_calls:
            return first_message.get("content", "")

        # 모델이 날씨 도구를 호출했다면 Python 함수로 실제 조회를 수행합니다.
        # 그 결과를 role="tool" 메시지로 다시 모델에 보내면, 모델이 사람이 읽기 좋은 답변으로 정리합니다.
        tool_messages = []
        for tool_call in tool_calls:
            tool_result = run_tool_call(tool_call)
            tool_messages.append({
                "role": "tool",
                "content": str(tool_result),
            })

        follow_up_payload = {
            "model": model,
            "messages": [
                *model_messages,
                first_message,
                *tool_messages,
            ],
            "stream": False,
        }

        follow_up_response = requests.post(url, json=follow_up_payload, timeout=120)
        if follow_up_response.status_code != 200:
            return f"Ollama 도구 응답 처리 오류: {follow_up_response.status_code}\n\n{follow_up_response.text}"

        return follow_up_response.json()["message"].get("content", "")

    except requests.exceptions.ConnectionError:
        return "Ollama 서버에 연결할 수 없습니다. 터미널에서 `ollama serve`가 실행 중인지 확인하세요."

    except requests.exceptions.Timeout:
        return "응답 시간이 초과되었습니다. 더 작은 모델을 사용하거나 다시 시도하세요."

    except Exception as e:
        return f"알 수 없는 오류가 발생했습니다: {e}"

# 4) 응답 생성
if user_text:
    st.session_state.messages.append({
        "role": "user",
        "content": user_text
    })

    with st.chat_message("user"):
        st.write(user_text)

    with st.chat_message("assistant"):
        with st.spinner("로컬 모델이 답변 생성 중입니다..."):
            reply = ollama_chat(st.session_state.messages)

        st.write(reply)

    st.session_state.messages.append({
        "role": "assistant",
        "content": reply
    })
