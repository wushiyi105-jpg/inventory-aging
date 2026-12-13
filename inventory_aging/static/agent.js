const out = document.getElementById("out");
document.getElementById("run").onclick = async () => {
  out.textContent = "运行中…";
  const res = await fetch("/agent/run", {method:"POST", headers:{"Content-Type":"application/json"}, body:document.getElementById("case").value});
  const data = await res.json();
  out.textContent = JSON.stringify(data, null, 2);
};

