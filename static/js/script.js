document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  const start = document.getElementById("scan-start");
  if (!start) return;
  const upload = document.getElementById("qr-upload");
  const uploadStart = document.getElementById("upload-start");
  const video = document.getElementById("scan-video");
  const note = document.getElementById("scan-note");
  const canvas = document.getElementById("scan-canvas");
  let stream;
  let stopped = false;

  const verificationPath = (raw) => {
    const value = raw.trim();
    const directId = value.match(/^DID-[A-F0-9]{12}$/i);
    if (directId) return `/verify/${directId[0].toUpperCase()}`;
    try {
      const url = new URL(value, window.location.origin);
      const match = url.pathname.match(/^\/verify\/(DID-[A-F0-9]{12})\/?$/i);
      if (match) return `/verify/${match[1].toUpperCase()}`;
    } catch (_) { /* Ignore malformed or unrelated QR contents. */ }
    return null;
  };

  const openQr = (raw) => {
    const path = verificationPath(raw);
    if (!path) return false;
    if (stream) stream.getTracks().forEach((track) => track.stop());
    window.location.assign(path);
    return true;
  };

  uploadStart?.addEventListener("click", () => upload?.click());
  upload?.addEventListener("change", async () => {
    const file = upload.files?.[0];
    if (!file) return;
    upload.value = "";
    try {
      if (!file.type.startsWith("image/")) {
        note.textContent = "Choose a PNG, JPEG, or other image file containing the QR code.";
        return;
      }
      note.textContent = "Checking the uploaded image…";
      const formData = new FormData();
      formData.append("qr_image", file);
      const response = await fetch("/decode-qr", { method: "POST", body: formData });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "The image could not be scanned.");
      window.location.assign(result.verification_url);
    } catch (_) {
      note.textContent = "Could not read a CampusID QR code from that image. Choose a clear PNG or JPEG, or enter the Digital ID above.";
    }
  });

  start.addEventListener("click", async () => {
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
      note.textContent = "QR scanning is not supported by this browser. Enter the Digital ID above or scan the QR with your phone camera.";
      return;
    }
    try {
      const detector = new BarcodeDetector({ formats: ["qr_code"] });
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      video.srcObject = stream;
      video.hidden = false;
      await video.play();
      start.textContent = "Camera active · point at a CampusID QR code";
      stopped = false;
      const scan = async () => {
        if (stopped) return;
        if (video.readyState >= 2) {
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          canvas.getContext("2d").drawImage(video, 0, 0);
          const hits = await detector.detect(canvas);
          if (hits.length) {
            stopped = openQr(hits[0].rawValue);
            if (stopped) return;
          }
        }
        window.requestAnimationFrame(scan);
      };
      scan();
    } catch (_) {
      note.textContent = "Camera access was unavailable. Enter the Digital ID above or scan the QR with your phone camera.";
    }
  });
});
