const out = document.getElementById("out");
document.getElementById("load").onclick = async () => {
  const res = await fetch("/sample");
  document.getElementById("case").value = JSON.stringify(await res.json(), null, 2);
};
document.getElementById("draft").onclick = async () => {
  const res = await fetch("/intake", {method:"POST", headers:{"Content-Type":"application/json"}, body:document.getElementById("case").value});
  out.textContent = JSON.stringify(await res.json(), null, 2);
};

