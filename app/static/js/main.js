// AutoGrade Client Interactions

// Client-side image brightness and blur check
function analyzeImageFile(file, warningContainerId) {
  const container = document.getElementById(warningContainerId);
  if (!container) return;
  container.innerHTML = "";
  
  if (!file.type.startsWith("image/")) {
    return; // Non-image files (PDF, DOCX) don't have pixel brightness check here
  }

  const reader = new FileReader();
  reader.onload = function(e) {
    const img = new Image();
    img.onload = function() {
      const canvas = document.createElement("canvas");
      const ctx = canvas.getContext("2d");
      
      // Scale down to 300px width for fast analysis
      const scale = 300 / img.width;
      canvas.width = 300;
      canvas.height = Math.round(img.height * scale);
      
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const data = imgData.data;
      
      let totalLuminance = 0;
      const gray = new Float32Array(canvas.width * canvas.height);
      
      for (let i = 0, p = 0; i < data.length; i += 4, p++) {
        // Luminance: 0.299 R + 0.587 G + 0.114 B
        const lum = 0.299 * data[i] + 0.587 * data[i+1] + 0.114 * data[i+2];
        gray[p] = lum;
        totalLuminance += lum;
      }
      
      const meanBrightness = totalLuminance / gray.length;
      const warnings = [];
      
      if (meanBrightness < 65) {
        warnings.push(`⚠️ Image is somewhat dark (brightness score: ${Math.round(meanBrightness)}/255). Ensure handwriting is legible.`);
      }
      
      // Simple Laplacian variance for sharpness
      const w = canvas.width;
      const h = canvas.height;
      let laplacianSum = 0;
      let laplacianSqSum = 0;
      let count = 0;
      
      for (let y = 1; y < h - 1; y += 2) {
        for (let x = 1; x < w - 1; x += 2) {
          const idx = y * w + x;
          const lap = gray[idx - w] + gray[idx + w] + gray[idx - 1] + gray[idx + 1] - 4 * gray[idx];
          laplacianSum += lap;
          laplacianSqSum += lap * lap;
          count++;
        }
      }
      
      const meanLap = laplacianSum / count;
      const lapVariance = (laplacianSqSum / count) - (meanLap * meanLap);
      
      if (lapVariance < 35) {
        warnings.push("⚠️ Image may be blurry or low contrast. Ensure handwriting is crisp.");
      }
      
      if (warnings.length > 0) {
        container.innerHTML = `
          <div class="p-3 bg-amber-50 border border-amber-200 rounded-lg text-amber-800 text-sm space-y-1">
            ${warnings.map(w => `<div>${w}</div>`).join('')}
          </div>
        `;
      }
    };
    img.src = e.target.result;
  };
  reader.readAsDataURL(file);
}

// Live recalculate total marks in review screen
function recalculateReviewTotal() {
  const markInputs = document.querySelectorAll('.question-mark-input');
  let total = 0;
  markInputs.forEach(input => {
    const val = parseFloat(input.value) || 0;
    total += val;
  });
  const totalDisplay = document.getElementById('live-total-display');
  if (totalDisplay) {
    totalDisplay.innerText = total.toFixed(1);
  }
}
