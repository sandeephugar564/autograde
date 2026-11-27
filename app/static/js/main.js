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

// ==========================================
// THEME MANAGER (Light / Dark Mode)
// ==========================================
// Coordinated with head script in base.html
window.updateThemeIcons = function(isDark) {
  if (typeof updateThemeButtons === 'function') {
    updateThemeButtons(isDark);
  }
};

// ==========================================
// TOAST NOTIFICATIONS
// ==========================================
window.showToast = function(message, type = 'info', duration = 4000) {
  let container = document.getElementById('toast-container');
  if (!container) {
    container = document.createElement('div');
    container.id = 'toast-container';
    document.body.appendChild(container);
  }

  const toast = document.createElement('div');
  toast.className = 'toast-item';

  let bgClass = 'bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-100';
  let iconName = 'info';
  let iconColor = 'text-teal-600 dark:text-teal-400';

  if (type === 'success') {
    bgClass = 'bg-emerald-50 dark:bg-emerald-950/80 border border-emerald-200 dark:border-emerald-800 text-emerald-900 dark:text-emerald-100';
    iconName = 'check-circle-2';
    iconColor = 'text-emerald-600 dark:text-emerald-400';
  } else if (type === 'error') {
    bgClass = 'bg-rose-50 dark:bg-rose-950/80 border border-rose-200 dark:border-rose-800 text-rose-900 dark:text-rose-100';
    iconName = 'alert-octagon';
    iconColor = 'text-rose-600 dark:text-rose-400';
  } else if (type === 'warning') {
    bgClass = 'bg-amber-50 dark:bg-amber-950/80 border border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-100';
    iconName = 'alert-triangle';
    iconColor = 'text-amber-600 dark:text-amber-400';
  }

  toast.className += ` ${bgClass}`;
  toast.innerHTML = `
    <i data-lucide="${iconName}" class="w-5 h-5 flex-shrink-0 ${iconColor} mt-0.5"></i>
    <div class="flex-1 text-sm font-medium leading-snug">${message}</div>
    <button type="button" class="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 ml-1 transition" onclick="this.closest('.toast-item').remove()">
      <i data-lucide="x" class="w-4 h-4"></i>
    </button>
    <div class="toast-progress" style="animation-duration: ${duration}ms;"></div>
  `;

  container.appendChild(toast);
  if (window.lucide) window.lucide.createIcons();

  const timer = setTimeout(() => {
    toast.classList.add('toast-leave');
    setTimeout(() => toast.remove(), 250);
  }, duration);

  toast.addEventListener('mouseenter', () => {
    const bar = toast.querySelector('.toast-progress');
    if (bar) bar.style.animationPlayState = 'paused';
    clearTimeout(timer);
  });
};

// ==========================================
// MOBILE MENU TOGGLE
// ==========================================
function toggleMobileMenu() {
  const menu = document.getElementById('mobile-nav-menu');
  if (menu) {
    menu.classList.toggle('hidden');
  }
}

// ==========================================
// ONBOARDING TOUR
// ==========================================
const TOUR_STEPS = {
  teacher: [
    {
      title: "Welcome to AutoGrade, Educator! 🎓",
      content: "AutoGrade simplifies grading assignments and exams with state-of-the-art AI. Let's take a quick 30-second tour of your workspace."
    },
    {
      title: "1. Create Assignments & Answer Keys 📝",
      content: "Click '+ New Assignment' to set up questions and marks. Upload your official answer key (PDF, DOCX, or text rubric) so the AI knows exactly how to grade."
    },
    {
      title: "2. Share Unique Code with Students 🔗",
      content: "Each assignment has a unique 6-character code (and shareable link). Give this code to your students to submit their answer sheets."
    },
    {
      title: "3. Review, Edit & Publish Results 🚀",
      content: "View AI-graded submissions side-by-side with original student papers. Adjust marks or feedback anytime, then click 'Publish Results' so students can view their grades."
    }
  ],
  student: [
    {
      title: "Welcome to AutoGrade, Student! 🎒",
      content: "Access your assignments, submit your work easily, and view detailed question-by-question feedback from your teachers and AI."
    },
    {
      title: "1. Join Assignments with Class Code 🔑",
      content: "Click 'Join Assignment' on your dashboard and enter the 6-character code provided by your instructor to access your tasks."
    },
    {
      title: "2. Upload Answer Papers 📄",
      content: "Submit PDFs, Word documents, or take photos of your handwritten sheets directly from your phone or computer."
    },
    {
      title: "3. Play Mini-Games While Waiting! 🎮",
      content: "While the AI grades your paper in the background (~30-60s), enjoy fun mini-games (Retro Snake, Academic Quiz) without losing your place."
    }
  ]
};

let currentTourIndex = 0;
let currentTourRole = 'teacher';

window.startOnboardingTour = function(role = 'teacher', force = false) {
  const key = `autograde_tour_seen_${role}`;
  if (!force && localStorage.getItem(key)) {
    return;
  }
  currentTourRole = role;
  currentTourIndex = 0;
  renderTourModal();
};

function renderTourModal() {
  let modal = document.getElementById('onboarding-tour-modal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'onboarding-tour-modal';
    modal.className = 'fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm animate-fade-in';
    document.body.appendChild(modal);
  }

  const steps = TOUR_STEPS[currentTourRole] || TOUR_STEPS.teacher;
  const currentStep = steps[currentTourIndex];
  const isLast = currentTourIndex === steps.length - 1;

  modal.innerHTML = `
    <div class="bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-3xl max-w-md w-full p-6 shadow-2xl relative text-left">
      <div class="flex justify-between items-center mb-4">
        <span class="text-xs font-bold uppercase tracking-wider text-teal-600 dark:text-teal-400 bg-teal-50 dark:bg-teal-950/80 px-2.5 py-1 rounded-full">
          Quick Guide &bull; Step ${currentTourIndex + 1} of ${steps.length}
        </span>
        <button type="button" onclick="closeTourModal()" class="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 p-1 rounded-lg">
          <i data-lucide="x" class="w-5 h-5"></i>
        </button>
      </div>

      <h3 class="text-xl font-bold text-slate-900 dark:text-slate-100 mb-2">${currentStep.title}</h3>
      <p class="text-sm text-slate-600 dark:text-slate-300 leading-relaxed mb-6">${currentStep.content}</p>

      <div class="flex items-center justify-between pt-4 border-t border-slate-100 dark:border-slate-700">
        <button type="button" onclick="${currentTourIndex > 0 ? 'prevTourStep()' : 'closeTourModal()'}" class="px-4 py-2 text-xs font-semibold text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200">
          ${currentTourIndex > 0 ? 'Back' : 'Skip Tour'}
        </button>
        <button type="button" onclick="${isLast ? 'finishTour()' : 'nextTourStep()'}" class="px-5 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-bold shadow-sm transition flex items-center space-x-1.5">
          <span>${isLast ? 'Get Started' : 'Next'}</span>
          <i data-lucide="${isLast ? 'check' : 'chevron-right'}" class="w-4 h-4"></i>
        </button>
      </div>
    </div>
  `;
  modal.classList.remove('hidden');
  if (window.lucide) window.lucide.createIcons();
}

function nextTourStep() {
  const steps = TOUR_STEPS[currentTourRole] || TOUR_STEPS.teacher;
  if (currentTourIndex < steps.length - 1) {
    currentTourIndex++;
    renderTourModal();
  }
}

function prevTourStep() {
  if (currentTourIndex > 0) {
    currentTourIndex--;
    renderTourModal();
  }
}

function finishTour() {
  localStorage.setItem(`autograde_tour_seen_${currentTourRole}`, 'true');
  closeTourModal();
  if (window.showToast) {
    window.showToast("You're all set! Enjoy using AutoGrade 🚀", 'success', 3000);
  }
}

function closeTourModal() {
  const modal = document.getElementById('onboarding-tour-modal');
  if (modal) {
    modal.classList.add('hidden');
  }
}

// Auto-run on DOMContentLoaded
document.addEventListener('DOMContentLoaded', () => {
  if (typeof updateThemeButtons === 'function') {
    updateThemeButtons();
  }
});

