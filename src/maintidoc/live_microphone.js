const pcmWorklet = `
class SpeechCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.listening = false;
    this.frame = new Int16Array(320); // 20 ms at 16 kHz
    this.offset = 0;
    this.energy = 0;
    this.preRoll = [];
    this.voiced = 0;
    this.silence = 0;
    this.activeFrames = 0;
    this.port.onmessage = ({ data }) => {
      this.listening = data === 'listen';
      this.offset = this.energy = this.voiced = this.silence = this.activeFrames = 0;
      this.preRoll = [];
    };
  }

  send(frame) {
    this.port.postMessage(frame.buffer, [frame.buffer]);
  }

  processFrame() {
    const frame = this.frame;
    // Detect activity locally so the call sends no ambient stream while waiting for speech.
    const voiced = Math.sqrt(this.energy / frame.length) >= 0.012;
    this.frame = new Int16Array(frame.length);
    this.offset = this.energy = 0;

    if (!this.activeFrames) {
      this.preRoll.push(frame);
      if (this.preRoll.length > 12) this.preRoll.shift();
      this.voiced = voiced ? this.voiced + 1 : 0;
      if (this.voiced === 3) {
        this.port.postMessage('begin');
        this.activeFrames = this.preRoll.length;
        for (const past of this.preRoll) this.send(past);
        this.preRoll = [];
      }
      return;
    }

    this.send(frame);
    this.activeFrames += 1;
    this.silence = voiced ? 0 : this.silence + 1;
    if (this.silence >= 40 || this.activeFrames >= 1475) {
      this.listening = false;
      this.port.postMessage('end');
    }
  }

  process(inputs) {
    if (!this.listening) return true;
    for (const sample of inputs[0]?.[0] || []) {
      this.energy += sample * sample;
      this.frame[this.offset++] = Math.round(Math.max(-1, Math.min(1, sample)) * 32767);
      if (this.offset === this.frame.length) {
        this.processFrame();
        if (!this.listening) break;
      }
    }
    return true;
  }
}
registerProcessor('maintidoc-speech', SpeechCapture);
`;

export default function render({ parentElement, data }) {
  const control = (name) => parentElement.querySelector(`[data-live="${name}"]`);
  const start = control('start');
  const hangup = control('hangup');
  const status = control('status');
  const transcript = control('transcript');
  const reply = control('reply');
  const sources = control('sources');
  const reading = control('reading');
  const cameraButton = control('camera-button');
  const cameraPanel = control('camera-panel');
  const cameraStatus = control('camera-status');
  const cameraConsent = control('camera-consent');
  const preview = control('preview');
  const avatar = control('avatar');
  const mouth = control('mouth');
  let socket;
  let microphone;
  let context;
  let encoder;
  let player;
  let attempt;
  let turn = 0;
  let audioTurn = null;
  let serverReady = false;
  let playbackPending = false;
  let reconnecting = false;
  let camera;
  let cameraRequest;
  let sharing = false;
  let recording = false;
  let disposed = false;

  cameraButton.hidden = !data.cameraEnabled;

  function showAvatar(state) {
    avatar.dataset.state = state;
  }

  function animateMouth(source, analyser) {
    const samples = new Float32Array(analyser.fftSize);
    let opening = 0;
    function draw() {
      if (player !== source) return;
      analyser.getFloatTimeDomainData(samples);
      const level = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
      opening += (Math.min(1, level * 6) - opening) * 0.4;
      mouth.setAttribute('ry', (2 + opening * 9).toFixed(2));
      requestAnimationFrame(draw);
    }
    draw();
  }

  function setMicrophone(enabled) {
    microphone?.getAudioTracks().forEach((track) => { track.enabled = enabled; });
    encoder?.port.postMessage(enabled ? 'listen' : 'pause');
  }

  function close(message) {
    attempt = null;
    audioTurn = null;
    serverReady = playbackPending = reconnecting = false;
    recording = false;
    stopCamera(false);
    setMicrophone(false);
    microphone?.getTracks().forEach((track) => track.stop());
    if (player) player.stop();
    if (context && context.state !== 'closed') context.close().catch(() => {});
    microphone = context = encoder = player = null;
    const connection = socket;
    socket = null;
    if (connection?.readyState === WebSocket.OPEN) connection.send('hangup');
    connection?.close();
    start.disabled = disposed;
    hangup.disabled = true;
    cameraButton.disabled = true;
    status.textContent = message;
    showAvatar('idle');
  }

  function stopCamera(notify = true) {
    cameraRequest = null;
    sharing = false;
    camera?.getTracks().forEach((track) => track.stop());
    camera = undefined;
    preview.srcObject = null;
    cameraPanel.hidden = true;
    cameraConsent.checked = false;
    cameraButton.textContent = 'Activer la caméra';
    cameraStatus.textContent = '';
    if (notify && socket?.readyState === WebSocket.OPEN) socket.send('camera:stop');
  }

  cameraButton.onclick = async () => {
    if (camera) {
      stopCamera();
      return;
    }
    const request = {};
    cameraRequest = request;
    cameraButton.disabled = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false, video: { width: { ideal: 1280 }, facingMode: { ideal: 'environment' } },
      });
      if (cameraRequest !== request || socket?.readyState !== WebSocket.OPEN) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      camera = stream;
      preview.srcObject = stream;
      cameraPanel.hidden = false;
      cameraButton.textContent = 'Couper la caméra';
      cameraStatus.textContent = 'Aperçu local. Activez le partage pour montrer le panneau à Gemini Live.';
    } catch {
      if (cameraRequest === request) cameraStatus.textContent = 'La caméra est indisponible ou son accès a été refusé.';
    } finally {
      if (cameraRequest === request) cameraButton.disabled = false;
    }
  };

  cameraConsent.onchange = () => {
    if (socket?.readyState !== WebSocket.OPEN) return;
    sharing = false;
    socket.send(cameraConsent.checked ? 'camera:share' : 'camera:stop');
    if (!cameraConsent.checked) cameraStatus.textContent = 'Aperçu local. Le partage est arrêté.';
  };

  async function shareFrame(connection, number) {
    if (!sharing || preview.readyState < 2) return;
    const canvas = document.createElement('canvas');
    const scale = Math.min(1, 960 / Math.max(preview.videoWidth, preview.videoHeight));
    canvas.width = Math.round(preview.videoWidth * scale);
    canvas.height = Math.round(preview.videoHeight * scale);
    if (Math.min(canvas.width, canvas.height) < 32) return;
    canvas.getContext('2d').drawImage(preview, 0, 0, canvas.width, canvas.height);
    const jpeg = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
    if (!jpeg || jpeg.size > 256 * 1024) {
      cameraStatus.textContent = 'L’image est trop volumineuse. Rapprochez-vous du panneau.';
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (socket === connection && sharing && recording && turn === number
          && connection.readyState === WebSocket.OPEN) {
        connection.send('frame:' + reader.result.split(',')[1]);
      }
    };
    reader.readAsDataURL(jpeg);
  }

  function listen() {
    if (!serverReady || playbackPending) return;
    if (turn >= data.maxTurns) {
      close('Limite de prises de parole atteinte. Vous pouvez démarrer un nouvel appel.');
      return;
    }
    status.textContent = 'À vous de parler';
    showAvatar('listening');
    setMicrophone(true);
  }

  async function play(wav, connection) {
    try {
      const audio = context;
      const buffer = await audio.decodeAudioData(wav);
      if (socket !== connection) return;
      player = audio.createBufferSource();
      player.buffer = buffer;
      const analyser = audio.createAnalyser();
      analyser.fftSize = 512;
      player.connect(analyser);
      analyser.connect(audio.destination);
      player.onended = () => {
        if (socket !== connection) return;
        player = null;
        playbackPending = false;
        showAvatar('idle');
        if (reconnecting && !serverReady) status.textContent = 'Reconnexion à Gemini Live…';
        listen();
      };
      status.textContent = 'L’assistant parle';
      player.start();
      showAvatar('speaking');
      if (!matchMedia('(prefers-reduced-motion: reduce)').matches) animateMouth(player, analyser);
    } catch {
      if (socket === connection) close('La lecture vocale a échoué. La réponse reste affichée.');
    }
  }

  start.onclick = async () => {
    const launch = {};
    attempt = launch;
    start.disabled = true;
    hangup.disabled = false;
    turn = 0;
    transcript.textContent = reply.textContent = sources.textContent = reading.textContent = '';
    status.textContent = 'Ouverture du microphone…';

    try {
      const audio = new AudioContext({ sampleRate: 16000 });
      context = audio;
      const resume = audio.resume();
      const capture = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      if (attempt !== launch) {
        capture.getTracks().forEach((track) => track.stop());
        return;
      }
      microphone = capture;
      setMicrophone(false);
      const module = URL.createObjectURL(new Blob([pcmWorklet], { type: 'text/javascript' }));
      try {
        await audio.audioWorklet.addModule(module);
        await resume;
      } finally {
        URL.revokeObjectURL(module);
      }
      if (attempt !== launch) return;
      encoder = new AudioWorkletNode(audio, 'maintidoc-speech', {
        channelCount: 1, channelCountMode: 'explicit', numberOfOutputs: 0,
      });
      audio.createMediaStreamSource(capture).connect(encoder);
      status.textContent = 'Connexion à Gemini Live…';
      const url = new URL(data.endpoint, window.location.href);
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
      const connection = new WebSocket(url);
      connection.binaryType = 'arraybuffer';
      socket = connection;
      connection.onopen = () => connection.send('consent');
      connection.onclose = () => {
        if (socket === connection) close('Appel terminé. Vous pouvez démarrer un nouvel appel.');
      };
      connection.onmessage = ({ data: raw }) => {
        if (socket !== connection) return;
        if (raw instanceof ArrayBuffer) {
          if (audioTurn === turn) {
            audioTurn = null;
            play(raw, connection);
          }
          return;
        }
        const event = JSON.parse(raw);
        if (event.turn !== undefined && event.turn !== turn) return;
        if (event.type === 'ready') {
          serverReady = true;
          reconnecting = false;
          if (!event.turn && data.cameraEnabled) cameraButton.disabled = false;
          listen();
        } else if (event.type === 'camera') {
          sharing = event.enabled && cameraConsent.checked;
          if (!event.enabled) cameraConsent.checked = false;
          cameraStatus.textContent = sharing ? 'Partage actif pendant vos prises de parole.'
            : 'Le partage avec Gemini Live est indisponible.';
        } else if (event.type === 'camera_frame') {
          cameraStatus.textContent = 'Image du panneau envoyée pour ce tour.';
        } else if (event.type === 'partial') {
          transcript.textContent = event.text;
        } else if (event.type === 'transcript') {
          transcript.textContent = event.text;
          status.textContent = 'MaintiDoc traite la demande…';
        } else if (event.type === 'reply') {
          reply.textContent = event.text;
          reading.textContent = event.panelCode ? `Panneau · ${event.panelCode} · ${event.panelSource}` : '';
          sources.textContent = event.citations.map(({ document_id, page }) => `${document_id} · page ${page}`).join(' · ');
          if (event.hasAudio) {
            audioTurn = event.turn;
            playbackPending = true;
            reconnecting = event.reconnecting;
          } else {
            close('Réponse écrite disponible. La lecture vocale est indisponible.');
          }
        } else if (event.type === 'unavailable' || event.type === 'quota') {
          close(event.type === 'quota' ? 'Quota Gemini Live atteint. Essayez Message vocal.'
            : 'Gemini Live est indisponible. Essayez Message vocal.');
        }
      };
      encoder.port.onmessage = ({ data: packet }) => {
        if (socket !== connection || connection.readyState !== WebSocket.OPEN) return;
        if (packet === 'begin') {
          serverReady = false;
          recording = true;
          turn += 1;
          transcript.textContent = reply.textContent = sources.textContent = reading.textContent = '';
          if (sharing) cameraStatus.textContent = 'Capture du panneau pour ce tour…';
          status.textContent = 'Microphone actif';
          showAvatar('hearing');
        } else if (packet === 'end') {
          recording = false;
          setMicrophone(false);
          status.textContent = 'Finalisation de la transcription…';
          showAvatar('thinking');
        }
        if (connection.bufferedAmount > 128 * 1024) {
          close('Le réseau est trop lent pour transmettre le microphone.');
          return;
        }
        connection.send(packet);
        if (packet === 'begin') shareFrame(connection, turn).catch(() => {
          if (socket === connection && sharing) cameraStatus.textContent = 'La capture du panneau a échoué.';
        });
      };
    } catch {
      if (attempt === launch) close('Vérifiez l’autorisation du microphone et réessayez.');
    }
  };

  hangup.onclick = () => close('Appel terminé');
  return () => {
    disposed = true;
    close('');
  };
}
