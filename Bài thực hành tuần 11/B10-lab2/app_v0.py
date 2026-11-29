from flask import Flask, request

app = Flask(__name__)
app.json.ensure_ascii = False


@app.post("/items")
def create_item():
    body = request.get_json(silent=True) or {}
    return {"id": 42, "name": body.get("name", "sample")}, 201


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
