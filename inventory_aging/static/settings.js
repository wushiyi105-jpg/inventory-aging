const out = document.getElementById("out");
const payload = () => ({base_url:document.getElementById("base_url").value, model:document.getElementById("model").value, api_key:document.getElementById("api_key").value});
document.getElementById("save").onclick = async () => {
  const res = await fetch("/settings/api", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload())});
  out.textContent = JSON.stringify(await res.json(), null, 2);
};
document.getElementById("test").onclick = async () => {
  const res = await fetch("/settings/test", {method:"POST"});
  out.textContent = JSON.stringify(await res.json(), null, 2);
};
document.getElementById("clear").onclick = async () => {
  const res = await fetch("/settings/key", {method:"DELETE"});
  out.textContent = JSON.stringify(await res.json(), null, 2);
};

