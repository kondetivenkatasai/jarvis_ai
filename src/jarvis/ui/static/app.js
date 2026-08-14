const byId = (id) => document.getElementById(id);
let lastSummary = "";

async function request(path, options = {}) {
  const response = await fetch(path, {headers:{"Content-Type":"application/json"}, ...options});
  if (!response.ok) throw new Error((await response.text()) || response.statusText);
  return response.json();
}
function show(value) { byId("result").textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2); }
async function refreshTasks() {
  const tasks = await request("/api/tasks");
  byId("tasks").replaceChildren(...tasks.map(t => Object.assign(document.createElement("li"), {textContent:`[${t.state}] ${t.agent_name}: ${t.command}`})));
}
async function refreshMemories() {
  const items = await request(`/api/memories?query=${encodeURIComponent(byId("memory-query").value)}`);
  byId("memories").replaceChildren(...items.map(item => Object.assign(document.createElement("li"), {textContent:`${item.key}: ${item.value}`})));
}
async function refreshSchedules() {
  const jobs = await request("/api/schedules");
  byId("schedules").replaceChildren(...jobs.map(job => { const li=document.createElement("li"); li.textContent=`${job.command} every ${job.interval_seconds}s (${job.enabled ? "active" : "cancelled"})`; if(job.enabled){const button=document.createElement("button"); button.textContent="Cancel"; button.onclick=async()=>{await request(`/api/schedules/${job.id}`,{method:"DELETE"}); refreshSchedules();}; li.append(" ",button);} return li; }));
}
byId("run").onclick = async () => {
  try { const run = await request("/api/runs", {method:"POST", body:JSON.stringify({command:byId("command").value, confirmation_granted:byId("confirm").checked})}); show("Working…");
    const poll = setInterval(async () => { const status = await request(`/api/runs/${run.run_id}`); if(status.status === "completed") { clearInterval(poll); lastSummary=status.task.summary || status.task.error || "Completed."; show(status); byId("speak").disabled=false; refreshTasks(); } }, 500);
  } catch (error) { show(`Error: ${error.message}`); }
};
byId("save-memory").onclick = async () => { try { await request("/api/memories", {method:"PUT",body:JSON.stringify({key:byId("memory-key").value,value:byId("memory-value").value})}); refreshMemories(); } catch(error) { show(`Error: ${error.message}`); } };
byId("search-memory").onclick = refreshMemories;
byId("refresh-tasks").onclick = refreshTasks;
byId("create-schedule").onclick = async () => { try { await request("/api/schedules", {method:"POST",body:JSON.stringify({command:byId("schedule-command").value,interval_seconds:Number(byId("schedule-seconds").value)})}); refreshSchedules(); } catch(error) { show(`Error: ${error.message}`); } };
byId("speak").onclick = () => { if ("speechSynthesis" in window) speechSynthesis.speak(new SpeechSynthesisUtterance(lastSummary)); };
byId("voice").onclick = () => { const Recognition=window.SpeechRecognition || window.webkitSpeechRecognition; if(!Recognition){show("Voice recognition is not supported by this browser. Use a Chromium browser or enter text.");return;} const recognition=new Recognition(); recognition.lang=navigator.language; recognition.onresult=e=>{byId("command").value=e.results[0][0].transcript;}; recognition.onerror=e=>show(`Voice input error: ${e.error}`); recognition.start(); };
refreshTasks(); refreshMemories(); refreshSchedules();
