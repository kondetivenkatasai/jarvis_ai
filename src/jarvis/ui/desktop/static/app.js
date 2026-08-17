/* JARVIS DESKTOP AI — INTERACTIVE APPLICATION SCRIPT */

document.addEventListener('DOMContentLoaded', () => {
    // DOM Elements
    const chatInput = document.getElementById('chatInput');
    const sendBtn = document.getElementById('sendBtn');
    const micBtn = document.getElementById('micBtn');
    const stopBtn = document.getElementById('stopBtn');
    const voiceWaveform = document.getElementById('voiceWaveform');
    const chatHistory = document.getElementById('chatHistory');
    const currentTabTitle = document.getElementById('currentTabTitle');
    const voiceAudioPlayer = document.getElementById('voiceAudioPlayer');

    // Badges & Widgets
    const voiceStateBadge = document.getElementById('voiceStateBadge');
    const activeTaskBadge = document.getElementById('activeTaskBadge');
    const voiceCardState = document.getElementById('voiceCardState');
    const voiceCardSub = document.getElementById('voiceCardSub');

    // Metrics
    const valCpu = document.getElementById('valCpu');
    const barCpu = document.getElementById('barCpu');
    const valRam = document.getElementById('valRam');
    const barRam = document.getElementById('barRam');
    const valDisk = document.getElementById('valDisk');
    const barDisk = document.getElementById('barDisk');
    const valNet = document.getElementById('valNet');
    const subNet = document.getElementById('subNet');

    // Task Stepper
    const taskStepperPanel = document.getElementById('taskStepperPanel');
    const stepperTaskGoal = document.getElementById('stepperTaskGoal');
    const stepperTaskState = document.getElementById('stepperTaskState');
    const stepperStepsList = document.getElementById('stepperStepsList');

    // State
    let currentVoiceState = 'READY';
    let currentThinkingBubble = null;
    let ws = null;
    let wsRetryCount = 0;
    let wsReconnectTimeout = null;

    // Audio Recording State
    let mediaStream = null;
    let mediaRecorder = null;
    let audioChunks = [];

    // Server Health Check & Initial Status
    async function checkServerHealth() {
        const statusIndicatorText = document.querySelector('.status-text');
        const statusDot = document.querySelector('.status-indicator .dot');
        
        try {
            const res = await fetch('/api/status');
            if (res.ok) {
                if (statusIndicatorText) statusIndicatorText.textContent = 'JARVIS RUNTIME ONLINE';
                if (statusDot) { statusDot.style.backgroundColor = '#10b981'; statusDot.style.boxShadow = '0 0 8px #10b981'; }
                return true;
            }
        } catch (err) {
            console.warn('[Server] Health check pending...', err);
        }
        
        if (statusIndicatorText) statusIndicatorText.textContent = 'CONNECTING TO JARVIS...';
        if (statusDot) { statusDot.style.backgroundColor = '#f59e0b'; statusDot.style.boxShadow = '0 0 8px #f59e0b'; }
        return false;
    }

    // Bounded Reconnecting WebSocket Connection
    async function connectWebSocket() {
        await checkServerHealth();

        if (ws) {
            try { ws.close(); } catch (e) {}
            ws = null;
        }

        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${window.location.host}/ws`;
        
        ws = new WebSocket(wsUrl);

        ws.onopen = () => {
            console.log('[WebSocket] Connected');
            wsRetryCount = 0;
            const statusIndicatorText = document.querySelector('.status-text');
            const statusDot = document.querySelector('.status-indicator .dot');
            if (statusIndicatorText) statusIndicatorText.textContent = 'JARVIS RUNTIME ONLINE';
            if (statusDot) { statusDot.style.backgroundColor = '#10b981'; statusDot.style.boxShadow = '0 0 8px #10b981'; }

            setInterval(() => {
                if (ws && ws.readyState === WebSocket.OPEN) {
                    ws.send('get_metrics');
                }
            }, 1500);
        };

        ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                handleServerEvent(data);
            } catch (err) {
                console.error('[WebSocket] JSON Parse Error', err);
            }
        };

        ws.onclose = () => {
            console.log('[WebSocket] Closed. Scheduling reconnect...');
            scheduleReconnect();
        };

        ws.onerror = (err) => {
            console.error('[WebSocket] Error', err);
        };
    }

    function scheduleReconnect() {
        if (wsReconnectTimeout) clearTimeout(wsReconnectTimeout);

        wsRetryCount++;
        const backoffMs = Math.min(10000, 1000 * Math.pow(1.5, wsRetryCount));
        
        const statusIndicatorText = document.querySelector('.status-text');
        const statusDot = document.querySelector('.status-indicator .dot');
        if (statusIndicatorText) statusIndicatorText.textContent = 'RECONNECTING...';
        if (statusDot) { statusDot.style.backgroundColor = '#f59e0b'; statusDot.style.boxShadow = '0 0 8px #f59e0b'; }

        wsReconnectTimeout = setTimeout(() => {
            connectWebSocket();
        }, backoffMs);
    }

    // Handle incoming events from Server EventBus Bridge
    function handleServerEvent(data) {
        if (data.type === 'SYSTEM_METRICS' || data.metrics) {
            updateMetrics(data.payload || data.metrics);
        }

        // Voice state updates
        if (data.payload && data.payload.state) {
            updateVoiceState(data.payload.state);
        }

        // Immediate Voice Transcription Event (Emitted as soon as Whisper completes)
        if (data.type === 'VOICE_TRANSCRIPTION_COMPLETED') {
            const text = (data.payload && data.payload.text) || '';
            if (text.trim()) {
                addChatMessage('USER', text, true, true);
                addThinkingBubble();
            }
        }

        // Task Stepper Events
        if (data.type === 'TASK_CREATED') {
            activeTaskBadge.textContent = 'Task Running';
            taskStepperPanel.classList.remove('hidden');
        } else if (data.type === 'STEP_STARTED' || data.type === 'STEP_COMPLETED' || data.type === 'STEP_FAILED' || data.type === 'STEP_SKIPPED') {
            updateTaskStep(data);
        } else if (data.type === 'TASK_COMPLETED' || data.type === 'TASK_FAILED') {
            activeTaskBadge.textContent = 'No Active Task';
            if (stepperTaskState) stepperTaskState.textContent = data.type === 'TASK_COMPLETED' ? 'COMPLETED' : 'FAILED';
        }
    }

    // Voice State UI Handler
    function updateVoiceState(state) {
        currentVoiceState = state;
        voiceStateBadge.textContent = `● VOICE ${state}`;
        voiceCardState.textContent = `● ${state}`;

        if (state === 'LISTENING') {
            micBtn.classList.add('active');
            stopBtn.classList.remove('hidden');
            voiceWaveform.classList.remove('hidden');
            voiceCardSub.textContent = 'Listening to your microphone...';
        } else if (state === 'TRANSCRIBING') {
            micBtn.classList.remove('active');
            stopBtn.classList.remove('hidden');
            voiceWaveform.classList.add('hidden');
            voiceCardSub.textContent = 'Transcribing audio with Whisper...';
        } else if (state === 'THINKING' || state === 'EXECUTING') {
            micBtn.classList.remove('active');
            stopBtn.classList.add('hidden');
            voiceWaveform.classList.add('hidden');
            voiceCardSub.textContent = 'Executing instructions...';
        } else if (state === 'SPEAKING') {
            micBtn.classList.remove('active');
            stopBtn.classList.add('hidden');
            voiceWaveform.classList.add('hidden');
            voiceCardSub.textContent = 'Speaking response with TTS...';
        } else {
            micBtn.classList.remove('active');
            stopBtn.classList.add('hidden');
            voiceWaveform.classList.add('hidden');
            voiceCardSub.textContent = 'Click microphone to speak';
            removeThinkingBubble();
        }
    }

    // Metrics Update Handler
    function updateMetrics(m) {
        if (!m) return;
        valCpu.textContent = `${m.cpu_percent}%`;
        barCpu.style.width = `${m.cpu_percent}%`;

        valRam.textContent = `${m.ram_percent}%`;
        barRam.style.width = `${m.ram_percent}%`;

        valDisk.textContent = `${m.disk_percent}%`;
        barDisk.style.width = `${m.disk_percent}%`;

        valNet.textContent = `${m.net_recv_kbps} KB/s`;
        subNet.textContent = `↑ ${m.net_sent_kbps} KB/s  ↓ ${m.net_recv_kbps} KB/s`;
    }

    // Task Step Stepper Handler
    function updateTaskStep(evt) {
        const payload = evt.payload || {};
        const stepId = payload.step_id || 'step';
        const toolName = payload.tool || 'step';
        const type = evt.type;

        let icon = '⏱️';
        let cls = 'running';
        if (type === 'STEP_COMPLETED') { icon = '✓'; cls = 'completed'; }
        if (type === 'STEP_FAILED') { icon = '✗'; cls = 'failed'; }
        if (type === 'STEP_SKIPPED') { icon = '⊘'; cls = 'skipped'; }

        let existing = document.getElementById(`step_${stepId}`);
        if (!existing) {
            existing = document.createElement('div');
            existing.id = `step_${stepId}`;
            existing.className = 'step-item';
            stepperStepsList.appendChild(existing);
        }
        existing.innerHTML = `<span class="step-icon ${cls}">${icon}</span> <span class="step-label">${toolName}</span>`;
    }

    // Add Thinking Bubble
    function addThinkingBubble() {
        removeThinkingBubble();
        const msgDiv = document.createElement('div');
        msgDiv.id = 'jarvisThinkingBubble';
        msgDiv.className = 'message bot thinking';
        msgDiv.innerHTML = `
            <div class="msg-avatar">J</div>
            <div class="msg-content">
                <div class="msg-author">JARVIS AI <span class="time-badge">${getTimeString()}</span></div>
                <div class="msg-text pulsing">Jarvis is thinking...</div>
            </div>
        `;
        chatHistory.appendChild(msgDiv);
        chatHistory.scrollTop = chatHistory.scrollHeight;
        currentThinkingBubble = msgDiv;
    }

    function removeThinkingBubble() {
        const el = document.getElementById('jarvisThinkingBubble');
        if (el) el.remove();
        currentThinkingBubble = null;
    }

    function getTimeString() {
        return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    }

    // Add Message to Chat History
    function addChatMessage(author, text, isUser = false, isVoice = false) {
        removeThinkingBubble();
        const msgDiv = document.createElement('div');
        msgDiv.className = `message ${isUser ? 'user' : 'bot'}`;
        
        const avatarText = isUser ? (isVoice ? '🎙️' : 'U') : 'J';
        const authorName = isUser ? (isVoice ? 'USER 🎙️ VOICE' : 'USER') : 'JARVIS AI';

        msgDiv.innerHTML = `
            <div class="msg-avatar">${avatarText}</div>
            <div class="msg-content">
                <div class="msg-author">${authorName} <span class="time-badge">${getTimeString()}</span></div>
                <div class="msg-text">${escapeHtml(text)}</div>
            </div>
        `;
        chatHistory.appendChild(msgDiv);
        chatHistory.scrollTop = chatHistory.scrollHeight;
    }

    function escapeHtml(str) {
        return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    // Send Typed Chat Input
    async function sendChatCommand() {
        const command = chatInput.value.strip ? chatInput.value.strip() : chatInput.value.trim();
        if (!command) return;

        addChatMessage('USER', command, true, false);
        chatInput.value = '';
        addThinkingBubble();

        try {
            const res = await fetch('/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ command: command, is_voice: false })
            });
            const data = await res.json();
            if (data.summary) {
                addChatMessage('JARVIS', data.summary, false, false);
            } else if (data.error) {
                addChatMessage('JARVIS', `Error: ${data.error}`, false, false);
            }
        } catch (err) {
            console.error('[Chat] Connection Error', err);
            removeThinkingBubble();
            const statusIndicatorText = document.querySelector('.status-text');
            if (statusIndicatorText) statusIndicatorText.textContent = 'DISCONNECTED';
            scheduleReconnect();
        }
    }

    // Start Browser Microphone Recording
    async function startBrowserRecording() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            addChatMessage('JARVIS', 'Microphone recording is not supported in this browser.', false, false);
            return;
        }

        try {
            mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
            audioChunks = [];
            
            try {
                mediaRecorder = new MediaRecorder(mediaStream);
            } catch (recErr) {
                // Fallback mimeType if default fails
                mediaRecorder = new MediaRecorder(mediaStream, { mimeType: 'audio/webm' });
            }

            mediaRecorder.ondataavailable = (event) => {
                if (event.data && event.data.size > 0) {
                    audioChunks.push(event.data);
                }
            };

            mediaRecorder.start(100);
            updateVoiceState('LISTENING');
        } catch (err) {
            console.error('[Browser Mic] Permission / Error', err);
            updateVoiceState('READY');
            addChatMessage('JARVIS', 'Microphone permission required. Please grant microphone access in browser settings.', false, false);
            voiceCardSub.textContent = 'Microphone permission required';
        }
    }

    // Stop Browser Microphone Recording & Transcribe
    async function stopBrowserRecording() {
        if (!mediaRecorder || mediaRecorder.state === 'inactive') {
            updateVoiceState('READY');
            return;
        }

        updateVoiceState('TRANSCRIBING');

        mediaRecorder.onstop = async () => {
            // Stop media stream tracks
            if (mediaStream) {
                mediaStream.getTracks().forEach(track => track.stop());
                mediaStream = null;
            }

            const audioBlob = new Blob(audioChunks, { type: 'audio/webm' });
            const formData = new FormData();
            formData.append('audio', audioBlob, 'recording.webm');

            try {
                const res = await fetch('/api/voice/transcribe', {
                    method: 'POST',
                    body: formData
                });
                const data = await res.json();
                const transcript = (data.text || data.transcription || '').trim();

                if (transcript) {
                    // 1. Render transcript immediately in user chat bubble
                    addChatMessage('USER', transcript, true, true);
                    // 2. Render thinking bubble
                    addThinkingBubble();
                    updateVoiceState('THINKING');

                    // 3. Dispatch to AgentRuntime chat endpoint
                    const chatRes = await fetch('/api/chat', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ command: transcript, is_voice: true })
                    });
                    const chatData = await chatRes.json();
                    
                    if (chatData.summary) {
                        addChatMessage('JARVIS', chatData.summary, false, false);
                    } else if (chatData.error) {
                        addChatMessage('JARVIS', `Error: ${chatData.error}`, false, false);
                    }
                } else {
                    addChatMessage('JARVIS', "Sorry, I couldn't understand that audio.", false, false);
                }
            } catch (err) {
                console.error('[Voice Transcribe] Error', err);
                addChatMessage('JARVIS', 'Voice transcription failed. Backend server unreachable.', false, false);
            } finally {
                updateVoiceState('READY');
            }
        };

        mediaRecorder.stop();
    }

    // Cancel Active Voice Recording / Processing
    async function cancelVoice() {
        if (mediaRecorder && mediaRecorder.state !== 'inactive') {
            try { mediaRecorder.stop(); } catch (e) {}
        }
        if (mediaStream) {
            mediaStream.getTracks().forEach(track => track.stop());
            mediaStream = null;
        }
        audioChunks = [];
        updateVoiceState('READY');

        try {
            await fetch('/api/voice/cancel', { method: 'POST' });
        } catch (e) {}
    }

    // Microphone Click Handler
    async function handleMicClick() {
        if (currentVoiceState === 'READY') {
            await startBrowserRecording();
        } else if (currentVoiceState === 'LISTENING') {
            await stopBrowserRecording();
        }
    }

    // Event Listeners
    sendBtn.addEventListener('click', sendChatCommand);
    chatInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') sendChatCommand();
    });

    micBtn.addEventListener('click', handleMicClick);
    stopBtn.addEventListener('click', cancelVoice);

    // Nav Tab Switching
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', () => {
            document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
            document.querySelectorAll('.view-panel').forEach(p => p.classList.add('hidden'));

            item.classList.add('active');
            const tabName = item.getAttribute('data-tab');
            currentTabTitle.textContent = item.querySelector('.nav-label').textContent;

            const targetPanel = document.getElementById(`tab-${tabName}`);
            if (targetPanel) targetPanel.classList.remove('hidden');
        });
    });

    // Autostart Setting Checkbox Listener
    const setAutostart = document.getElementById('set_autostart_windows');
    if (setAutostart) {
        setAutostart.addEventListener('change', async (e) => {
            try {
                await fetch('/api/settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ autostart_windows: e.target.checked })
                });
            } catch (err) {
                console.error('[Settings] Autostart update failed', err);
            }
        });
    }

    // Initial Connection
    connectWebSocket();
});
