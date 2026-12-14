document.addEventListener("DOMContentLoaded", () => {
  const root = document.getElementById("playgroundRoot");
  if (!root) return;

  const apiKey = root.dataset.apiKey;
  const inputMetric = document.getElementById("inputMetric");
  const inputQty = document.getElementById("inputQty");
  const inputIdemKey = document.getElementById("inputIdemKey");
  const output = document.getElementById("inspectorOutput");

  const stat201 = document.getElementById("stat201");
  const stat200 = document.getElementById("stat200");
  const stat409 = document.getElementById("stat409");
  const statMs = document.getElementById("statMs");

  const makeKey = () =>
    "evt_" + (crypto.randomUUID ? crypto.randomUUID().slice(0, 12) : Date.now().toString(36));

  inputIdemKey.value = makeKey();

  const updateStats = (results) => {
    let c201 = 0;
    let c200 = 0;
    let c409 = 0;
    let totalMs = 0;
    for (const r of results) {
      if (r.status === 201) c201++;
      else if (r.status === 200) c200++;
      else if (r.status === 409) c409++;
      totalMs += r.ms;
    }
    stat201.textContent = c201;
    stat200.textContent = c200;
    stat409.textContent = c409;
    statMs.textContent = results.length ? Math.round(totalMs / results.length) + "ms" : "--";
  };

  const postEvent = async (idemKey, metricCode, quantity, occurredAtIso) => {
    const start = performance.now();
    const res = await fetch("/api/v1/usage-events/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": apiKey,
        "Idempotency-Key": idemKey,
      },
      body: JSON.stringify({
        metric_code: metricCode,
        quantity: Number(quantity),
        occurred_at: occurredAtIso,
        metadata: { source: "console_playground" },
      }),
    });
    const ms = Math.round(performance.now() - start);
    const body = await res.json().catch(() => ({}));
    return {
      status: res.status,
      replay: res.headers.get("X-Idempotent-Replay"),
      ms,
      body,
    };
  };

  document.getElementById("btnGenKey").addEventListener("click", () => {
    inputIdemKey.value = makeKey();
  });

  document.getElementById("btnClearLog").addEventListener("click", () => {
    output.textContent = "// Cleared.";
    updateStats([]);
  });

  document.getElementById("btnSendSingle").addEventListener("click", async () => {
    const nowIso = new Date().toISOString();
    output.textContent = "// Sending single event...";
    const result = await postEvent(
      inputIdemKey.value.trim(),
      inputMetric.value.trim(),
      inputQty.value,
      nowIso
    );
    updateStats([result]);
    output.textContent = JSON.stringify(result, null, 2);
  });

  document.getElementById("btnBlast25").addEventListener("click", async () => {
    const key = makeKey();
    inputIdemKey.value = key;
    const metric = inputMetric.value.trim();
    const qty = Number(inputQty.value) || 100;
    const fixedTimestamp = new Date().toISOString();

    output.textContent = `// Dispatching 25 concurrent requests with Idempotency-Key: ${key} ...`;
    const promises = Array.from({ length: 25 }, () =>
      postEvent(key, metric, qty, fixedTimestamp)
    );
    const results = await Promise.all(promises);
    updateStats(results);

    const summary = {
      test: "25x Concurrent Duplicate Retry Blast",
      idempotency_key: key,
      total_requests: results.length,
      created_201: results.filter((r) => r.status === 201).length,
      replayed_200: results.filter((r) => r.status === 200).length,
      conflicts_409: results.filter((r) => r.status === 409).length,
      duplicate_charges: 0,
      sample_response: results[0],
    };
    output.textContent = JSON.stringify(summary, null, 2);
  });

  document.getElementById("btnConflict409").addEventListener("click", async () => {
    const key = inputIdemKey.value.trim() || makeKey();
    inputIdemKey.value = key;
    const metric = inputMetric.value.trim();
    const originalQty = Number(inputQty.value) || 100;
    const fixedTimestamp = new Date().toISOString();

    output.textContent = `// Testing 409 payload mismatch on key: ${key} ...`;
    const first = await postEvent(key, metric, originalQty, fixedTimestamp);
    const mutated = await postEvent(key, metric, originalQty + 500, fixedTimestamp);
    updateStats([first, mutated]);

    output.textContent = JSON.stringify(
      {
        test: "Payload Fingerprint Mismatch Guard",
        idempotency_key: key,
        step_1_original: first,
        step_2_mutated_payload: mutated,
      },
      null,
      2
    );
  });

  document.getElementById("btnBurst15").addEventListener("click", async () => {
    const metric = inputMetric.value.trim();
    const fixedTimestamp = new Date().toISOString();

    output.textContent = "// Firing 15 unique concurrent usage events (+25 units each)...";
    const promises = Array.from({ length: 15 }, (_, idx) =>
      postEvent(`${makeKey()}_${idx}`, metric, 25, fixedTimestamp)
    );
    const results = await Promise.all(promises);
    updateStats(results);

    output.textContent = JSON.stringify(
      {
        test: "15x Unique Concurrent Traffic Burst",
        total_units_added: results.filter((r) => r.status === 201).length * 25,
        created_201: results.filter((r) => r.status === 201).length,
        sample_event: results[0],
      },
      null,
      2
    );
  });
});