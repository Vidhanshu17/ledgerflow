document.addEventListener("DOMContentLoaded", () => {
  const dataEl = document.getElementById("daily-series-data");
  const canvas = document.getElementById("dailyUsageChart");
  if (!dataEl || !canvas || typeof Chart === "undefined") return;

  const series = JSON.parse(dataEl.textContent || "[]");
  const labels = series.map((item) => {
    const [y, m, d] = item.date.split("-");
    const dt = new Date(Number(y), Number(m) - 1, Number(d));
    return dt.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  });
  const values = series.map((item) => item.total_quantity);

  new Chart(canvas, {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "Units",
          data: values,
          backgroundColor: "#27272a",
          hoverBackgroundColor: "#1d4ed8",
          borderRadius: { topLeft: 3, topRight: 3 },
          borderSkipped: "bottom",
          barPercentage: 0.56,
          categoryPercentage: 0.82,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: "#18181b",
          titleFont: { family: "Plus Jakarta Sans", size: 12, weight: "600" },
          bodyFont: { family: "IBM Plex Mono", size: 12 },
          padding: 10,
          cornerRadius: 6,
          displayColors: false,
          callbacks: {
            label: (ctx) => `${ctx.parsed.y.toLocaleString()} metered units`,
          },
        },
      },
      scales: {
        x: {
          grid: { display: false },
          border: { color: "#e3e0d8" },
          ticks: {
            color: "#78716c",
            maxRotation: 0,
            autoSkip: true,
            maxTicksLimit: 7,
            font: { family: "IBM Plex Mono", size: 11 },
          },
        },
        y: {
          beginAtZero: true,
          border: { display: false },
          grid: {
            color: "#ece9e1",
            tickLength: 0,
          },
          ticks: {
            color: "#78716c",
            padding: 8,
            font: { family: "IBM Plex Mono", size: 11 },
          },
        },
      },
    },
  });
});