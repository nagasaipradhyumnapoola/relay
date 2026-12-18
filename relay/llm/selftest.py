"""Offline smoke test for the packaged, owned local model (no user desktop data)."""
def selftest():
    import base64
    import io
    import json
    from PIL import Image
    from relay.llm.local import LocalRuntime
    from relay.llm.client import LLMClient
    runtime = LocalRuntime()
    try:
        route = runtime.start()
        if route is None:
            print("LOCAL AI SELFTEST FAILED (runtime unavailable)")
            return 1
        client = LLMClient()
        fmt = {"type":"json_object"}
        text = "".join(client.stream_chat(route, [
            {"role":"user","content":"Return a JSON object containing only the key action with value wait."}
        ], max_tokens=40, temperature=0.0, response_format=fmt))
        if json.loads(text).get("action") != "wait":
            print("LOCAL AI SELFTEST FAILED (structured planning)")
            return 1
        image = Image.new("RGB", (224,224), (240, 14, 14))
        buf = io.BytesIO(); image.save(buf, "PNG")
        data = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        result = "".join(client.stream_chat(route, [{"role":"user","content":[
            {"type":"text","text":"What is the dominant color of this image? Return JSON with key color and a single English color word."},
            {"type":"image_url","image_url":{"url":data}},
        ]}], max_tokens=50, temperature=0.0, response_format=fmt))
        color = str(json.loads(result).get("color","")).lower()
        if "red" not in color:
            print("LOCAL AI SELFTEST FAILED (multimodal vision)")
            return 1
        print("LOCAL AI SELFTEST OK (offline structured planning + image recognition)")
        return 0
    except Exception as e:
        print("LOCAL AI SELFTEST FAILED:", type(e).__name__)
        return 1
    finally:
        runtime.close()
