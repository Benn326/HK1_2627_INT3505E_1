import time
from flask import Flask, jsonify, request
from prometheus_flask_exporter import PrometheusMetrics

app = Flask(__name__)
app.json.ensure_ascii = False
metrics = PrometheusMetrics(app)


@app.route("/orders", methods=["POST"])
def create_order():
    delay = request.args.get("delay", type=float)
    if delay and 0 < delay <= 5:
        time.sleep(delay)
    if request.args.get("fail") == "1":
        return jsonify({"error": "simulated server error"}), 500
    return jsonify({"id": 42}), 201


@app.route("/health")
def health():
    return "ok", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
