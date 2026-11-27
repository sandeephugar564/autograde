// AutoGrade Mini-Games Suite for Waiting Screen
// Keeps only: Retro Snake & Academic Quiz

(function() {
  let activeGame = 'snake';
  let activeSubmissionId = null;
  let statusPollTimer = null;
  let gameTimers = [];

  function clearAllGameTimers() {
    gameTimers.forEach(t => clearInterval(t) || clearTimeout(t));
    gameTimers = [];
  }

  function getHighScore(gameKey) {
    return parseInt(localStorage.getItem(`autograde_hs_${gameKey}`) || '0', 10);
  }

  function setHighScore(gameKey, score) {
    const current = getHighScore(gameKey);
    if (score > current) {
      localStorage.setItem(`autograde_hs_${gameKey}`, score.toString());
      return true;
    }
    return false;
  }

  // ========================================================
  // 1. RETRO CANVAS SNAKE GAME
  // ========================================================
  function renderSnakeGame(container) {
    clearAllGameTimers();
    const hs = getHighScore('snake');

    container.innerHTML = `
      <div class="space-y-4 max-w-sm mx-auto text-center">
        <div class="flex justify-between items-center text-xs text-slate-600 dark:text-slate-300 bg-slate-100 dark:bg-slate-700/50 p-3 rounded-xl border border-slate-200 dark:border-slate-600">
          <div>Score: <strong id="snake-score" class="text-teal-600 dark:text-teal-400 font-bold text-sm">0</strong></div>
          <div>Personal Best: <strong class="text-amber-600 dark:text-amber-400 font-bold text-sm">${hs}</strong></div>
          <button id="snake-restart-btn" type="button" class="px-2.5 py-1 bg-white dark:bg-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-600 rounded-lg text-slate-700 dark:text-slate-200 font-semibold transition">
            Restart
          </button>
        </div>

        <div class="relative inline-block border-2 border-slate-300 dark:border-slate-600 rounded-2xl overflow-hidden shadow-md bg-slate-950">
          <canvas id="snake-canvas" width="280" height="280" class="block"></canvas>
          <div id="snake-overlay" class="hidden absolute inset-0 bg-slate-950/85 flex flex-col items-center justify-center p-4 text-white animate-fade-in">
            <div class="text-xl font-extrabold mb-1">Game Over! 💥</div>
            <div class="text-xs text-slate-300 mb-3" id="snake-final-msg">Score: 0</div>
            <button id="snake-retry-btn" type="button" class="px-5 py-2.5 bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold rounded-xl shadow-sm transition">
              Play Again
            </button>
          </div>
        </div>

        <!-- Desktop keyboard instruction -->
        <p class="hidden sm:block text-[11px] text-slate-400 dark:text-slate-400">Use <kbd class="px-1.5 py-0.5 bg-slate-200 dark:bg-slate-700 rounded text-slate-700 dark:text-slate-200 font-mono">Arrow Keys</kbd> or <kbd class="px-1.5 py-0.5 bg-slate-200 dark:bg-slate-700 rounded text-slate-700 dark:text-slate-200 font-mono">W A S D</kbd> to steer.</p>

        <!-- Touch Controls for Mobile/Tablets -->
        <div class="grid grid-cols-3 gap-2 max-w-[200px] mx-auto select-none sm:hidden pt-1">
          <div></div>
          <button type="button" class="snake-dpad py-3 bg-slate-200 dark:bg-slate-700 active:bg-teal-600 active:text-white rounded-xl font-bold text-slate-800 dark:text-slate-100 shadow-sm" data-dir="UP">⬆️</button>
          <div></div>
          <button type="button" class="snake-dpad py-3 bg-slate-200 dark:bg-slate-700 active:bg-teal-600 active:text-white rounded-xl font-bold text-slate-800 dark:text-slate-100 shadow-sm" data-dir="LEFT">⬅️</button>
          <button type="button" class="snake-dpad py-3 bg-slate-200 dark:bg-slate-700 active:bg-teal-600 active:text-white rounded-xl font-bold text-slate-800 dark:text-slate-100 shadow-sm" data-dir="DOWN">⬇️</button>
          <button type="button" class="snake-dpad py-3 bg-slate-200 dark:bg-slate-700 active:bg-teal-600 active:text-white rounded-xl font-bold text-slate-800 dark:text-slate-100 shadow-sm" data-dir="RIGHT">➡️</button>
        </div>
      </div>
    `;

    const canvas = document.getElementById('snake-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const grid = 14;
    const tileCount = canvas.width / grid;

    let snake = [{ x: 10, y: 10 }, { x: 9, y: 10 }, { x: 8, y: 10 }];
    let apple = { x: 15, y: 10 };
    let dx = 1;
    let dy = 0;
    let score = 0;
    let isGameOver = false;

    function placeApple() {
      apple = {
        x: Math.floor(Math.random() * tileCount),
        y: Math.floor(Math.random() * tileCount)
      };
    }

    function gameLoop() {
      if (isGameOver) return;

      const head = { x: snake[0].x + dx, y: snake[0].y + dy };

      // Wall collision
      if (head.x < 0 || head.x >= tileCount || head.y < 0 || head.y >= tileCount) {
        endGame();
        return;
      }

      // Self collision
      for (let segment of snake) {
        if (segment.x === head.x && segment.y === head.y) {
          endGame();
          return;
        }
      }

      snake.unshift(head);

      // Check apple
      if (head.x === apple.x && head.y === apple.y) {
        score += 10;
        const scoreEl = document.getElementById('snake-score');
        if (scoreEl) scoreEl.innerText = score;
        placeApple();
      } else {
        snake.pop();
      }

      // Draw Background
      ctx.fillStyle = '#0f172a';
      ctx.fillRect(0, 0, canvas.width, canvas.height);

      // Draw Grid lines subtle
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.03)';
      for (let i = 0; i < canvas.width; i += grid) {
        ctx.beginPath();
        ctx.moveTo(i, 0);
        ctx.lineTo(i, canvas.height);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(0, i);
        ctx.lineTo(canvas.width, i);
        ctx.stroke();
      }

      // Draw Apple
      ctx.fillStyle = '#ef4444';
      ctx.beginPath();
      ctx.arc(apple.x * grid + grid / 2, apple.y * grid + grid / 2, grid / 2 - 1.5, 0, Math.PI * 2);
      ctx.fill();

      // Draw Snake
      snake.forEach((segment, i) => {
        ctx.fillStyle = i === 0 ? '#14b8a6' : '#0d9488';
        ctx.fillRect(segment.x * grid + 1, segment.y * grid + 1, grid - 2, grid - 2);
      });
    }

    function endGame() {
      isGameOver = true;
      const overlay = document.getElementById('snake-overlay');
      const finalMsg = document.getElementById('snake-final-msg');
      if (overlay) overlay.classList.remove('hidden');
      const isNew = setHighScore('snake', score);
      if (finalMsg) {
        finalMsg.innerHTML = `Your Score: <strong>${score}</strong> ${isNew ? '<br><span class="text-amber-400 font-bold">🏆 New Personal Best!</span>' : ''}`;
      }
    }

    const interval = setInterval(gameLoop, 110);
    gameTimers.push(interval);

    function changeDir(newDx, newDy) {
      if (newDx !== -dx && newDy !== -dy) {
        dx = newDx;
        dy = newDy;
      }
    }

    const keyHandler = (e) => {
      const target = e.target;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA')) return;
      if (e.key === 'ArrowUp' || e.key === 'w' || e.key === 'W') { changeDir(0, -1); e.preventDefault(); }
      else if (e.key === 'ArrowDown' || e.key === 's' || e.key === 'S') { changeDir(0, 1); e.preventDefault(); }
      else if (e.key === 'ArrowLeft' || e.key === 'a' || e.key === 'A') { changeDir(-1, 0); e.preventDefault(); }
      else if (e.key === 'ArrowRight' || e.key === 'd' || e.key === 'D') { changeDir(1, 0); e.preventDefault(); }
    };
    window.addEventListener('keydown', keyHandler);

    container.querySelectorAll('.snake-dpad').forEach(btn => {
      btn.addEventListener('click', () => {
        const d = btn.dataset.dir;
        if (d === 'UP') changeDir(0, -1);
        if (d === 'DOWN') changeDir(0, 1);
        if (d === 'LEFT') changeDir(-1, 0);
        if (d === 'RIGHT') changeDir(1, 0);
      });
    });

    const restartBtn = document.getElementById('snake-restart-btn');
    if (restartBtn) {
      restartBtn.addEventListener('click', () => {
        window.removeEventListener('keydown', keyHandler);
        renderSnakeGame(container);
      });
    }

    const retryBtn = document.getElementById('snake-retry-btn');
    if (retryBtn) {
      retryBtn.addEventListener('click', () => {
        window.removeEventListener('keydown', keyHandler);
        renderSnakeGame(container);
      });
    }
  }

  // ========================================================
  // 2. ACADEMIC TRIVIA QUIZ GAME
  // ========================================================
  const QUIZ_QUESTIONS = [
    {
      q: "Which planet has the strongest gravitational pull in our solar system?",
      options: ["Earth", "Jupiter", "Saturn", "Mars"],
      correct: 1,
      fact: "Jupiter has 2.4 times Earth's surface gravity!"
    },
    {
      q: "What is the primary chemical element found in diamonds?",
      options: ["Silicon", "Carbon", "Nitrogen", "Iron"],
      correct: 1,
      fact: "Diamonds are crystalline pure Carbon formed under intense subterranean heat and pressure."
    },
    {
      q: "Who is celebrated as the pioneer of computer programming algorithms?",
      options: ["Alan Turing", "Ada Lovelace", "Grace Hopper", "Charles Babbage"],
      correct: 1,
      fact: "Ada Lovelace wrote the first published computer algorithm for Babbage's Analytical Engine in 1843."
    },
    {
      q: "What is the approximate speed of light in a vacuum?",
      options: ["300,000 km/s", "150,000 km/s", "1,000,000 km/s", "30,000 km/s"],
      correct: 0,
      fact: "The speed of light in vacuum is precisely 299,792,458 meters per second (~300,000 km/s)."
    },
    {
      q: "Which cellular organelle is responsible for generating most of the cell's ATP energy?",
      options: ["Ribosome", "Nucleus", "Mitochondria", "Golgi apparatus"],
      correct: 2,
      fact: "Mitochondria are known as the powerhouse of eukaryotic cells."
    },
    {
      q: "What is the most abundant gas in Earth's atmosphere?",
      options: ["Oxygen", "Carbon Dioxide", "Nitrogen", "Argon"],
      correct: 2,
      fact: "Nitrogen makes up approximately 78% of Earth's atmosphere, followed by Oxygen at 21%."
    },
    {
      q: "In calculus, what does the derivative of a position-time function represent?",
      options: ["Acceleration", "Velocity", "Displacement", "Jerk"],
      correct: 1,
      fact: "Velocity is the first time derivative of position, and acceleration is the second derivative."
    }
  ];

  function renderQuizGame(container) {
    clearAllGameTimers();
    // Pick 5 random questions
    const shuffled = [...QUIZ_QUESTIONS].sort(() => Math.random() - 0.5).slice(0, 5);
    let qIdx = 0;
    let score = 0;
    const hs = getHighScore('quiz');

    function showQ() {
      if (qIdx >= shuffled.length) {
        const isNew = setHighScore('quiz', score);
        container.innerHTML = `
          <div class="max-w-sm mx-auto text-center p-6 bg-slate-50 dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 space-y-4 animate-fade-in">
            <h4 class="text-xl font-bold text-slate-900 dark:text-slate-100">Quiz Complete! 🎯</h4>
            <p class="text-sm text-slate-600 dark:text-slate-300">
              You scored <strong class="text-teal-600 dark:text-teal-400 text-lg">${score} / ${shuffled.length}</strong>
            </p>
            ${isNew ? '<p class="text-xs text-amber-500 font-bold">🏆 New Best Score!</p>' : ''}
            <button id="quiz-replay-btn" type="button" class="px-5 py-2.5 bg-teal-600 hover:bg-teal-700 text-white rounded-xl text-xs font-bold transition">
              Play Again
            </button>
          </div>
        `;
        document.getElementById('quiz-replay-btn').addEventListener('click', () => renderQuizGame(container));
        return;
      }

      const item = shuffled[qIdx];
      container.innerHTML = `
        <div class="space-y-4 max-w-sm mx-auto">
          <div class="flex justify-between items-center text-xs text-slate-600 dark:text-slate-300 bg-slate-100 dark:bg-slate-700/50 p-3 rounded-xl border border-slate-200 dark:border-slate-600">
            <div>Question: <strong>${qIdx + 1} / ${shuffled.length}</strong></div>
            <div>Score: <strong class="text-teal-600 dark:text-teal-400 font-bold">${score}</strong></div>
            <div>Best: <strong class="text-amber-600 dark:text-amber-400 font-bold">${hs}</strong></div>
          </div>

          <div class="p-5 bg-slate-50 dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 space-y-3">
            <h4 class="text-sm font-bold text-slate-800 dark:text-slate-100 leading-snug">${item.q}</h4>
            <div class="space-y-2 pt-1" id="quiz-opts">
              ${item.options.map((opt, i) => `
                <button type="button" class="quiz-opt-btn w-full p-2.5 text-left text-xs font-medium rounded-xl border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900 hover:bg-teal-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 transition" data-opt="${i}">
                  ${opt}
                </button>
              `).join('')}
            </div>
            <div id="quiz-fact" class="hidden p-3 rounded-xl text-xs leading-relaxed animate-fade-in"></div>
          </div>
        </div>
      `;

      const optBtns = container.querySelectorAll('.quiz-opt-btn');
      const factDiv = document.getElementById('quiz-fact');

      optBtns.forEach(btn => {
        btn.addEventListener('click', () => {
          const chosen = parseInt(btn.dataset.opt, 10);
          optBtns.forEach(b => b.disabled = true);
          if (chosen === item.correct) {
            btn.classList.add('!bg-emerald-500', '!text-white', '!border-emerald-600');
            score++;
            factDiv.className = 'p-3 rounded-xl text-xs bg-emerald-50 dark:bg-emerald-950/80 text-emerald-800 dark:text-emerald-200 border border-emerald-200 dark:border-emerald-800';
            factDiv.innerHTML = `<strong>Correct!</strong> ${item.fact}`;
          } else {
            btn.classList.add('!bg-rose-500', '!text-white', '!border-rose-600');
            optBtns[item.correct].classList.add('!bg-emerald-500', '!text-white', '!border-emerald-600');
            factDiv.className = 'p-3 rounded-xl text-xs bg-rose-50 dark:bg-rose-950/80 text-rose-800 dark:text-rose-200 border border-rose-200 dark:border-rose-800';
            factDiv.innerHTML = `<strong>Not quite.</strong> ${item.fact}`;
          }
          factDiv.classList.remove('hidden');

          setTimeout(() => {
            qIdx++;
            showQ();
          }, 1800);
        });
      });
    }

    showQ();
  }

  // ========================================================
  // MAIN HUB INITIALIZER & STATUS POLLER
  // ========================================================
  window.initWaitingGamesHub = function(containerId, submissionId) {
    const root = document.getElementById(containerId);
    if (!root) return;
    activeSubmissionId = submissionId;

    root.innerHTML = `
      <div class="bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-3xl p-6 shadow-sm space-y-6">
        
        <!-- Live Grading Notification Banner (Hidden until completed) -->
        <div id="grading-complete-banner" class="hidden p-4 rounded-2xl bg-emerald-50 dark:bg-emerald-950/80 border-2 border-emerald-400 text-emerald-900 dark:text-emerald-100 flex flex-col sm:flex-row justify-between items-center gap-3 animate-fade-in shadow-md">
          <div class="flex items-center space-x-3 text-left">
            <span class="text-2xl">🎉</span>
            <div>
              <h4 class="font-bold text-sm">Grading Completed!</h4>
              <p class="text-xs text-emerald-700 dark:text-emerald-300" id="grading-complete-text">Your AI evaluation is ready.</p>
            </div>
          </div>
          <button type="button" onclick="window.location.reload()" class="px-5 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold rounded-xl shadow transition flex items-center space-x-1.5 flex-shrink-0">
            <span>View Full Results</span>
            <i data-lucide="arrow-right" class="w-4 h-4"></i>
          </button>
        </div>

        <!-- Waiting Header & Progress -->
        <div class="text-center space-y-2">
          <div class="inline-flex items-center space-x-2 px-3 py-1 bg-amber-50 dark:bg-amber-950/80 border border-amber-200 dark:border-amber-800 rounded-full text-amber-800 dark:text-amber-300 text-xs font-bold">
            <div class="loader-spinner !w-3.5 !h-3.5 !border-amber-600 !border-t-transparent"></div>
            <span id="grading-status-badge">AI Evaluation in Progress (~30-60s)</span>
          </div>
          <h3 class="text-lg font-bold text-slate-900 dark:text-slate-100">Play While You Wait</h3>
          <p class="text-xs text-slate-500 dark:text-slate-400">Gemini AI is reviewing your answers. Enjoy a quick game while you wait, or hide the games anytime!</p>
        </div>

        <!-- Game Navigation Tabs (Only Snake & Quiz) -->
        <div class="flex flex-wrap items-center justify-center gap-2 border-b border-slate-100 dark:border-slate-700 pb-3">
          <button type="button" class="game-tab-btn px-4 py-2 rounded-xl text-xs font-semibold bg-teal-600 text-white shadow-sm transition flex items-center space-x-1.5" data-game="snake">
            <span>🐍 Retro Snake</span>
          </button>
          <button type="button" class="game-tab-btn px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 transition flex items-center space-x-1.5" data-game="quiz">
            <span>🎯 Academic Quiz</span>
          </button>
          <button type="button" id="game-close-toggle" class="px-3 py-2 rounded-xl text-xs font-semibold text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition ml-2">
            Hide Game
          </button>
        </div>

        <!-- Active Game Display Area -->
        <div id="game-canvas-area" class="min-h-[220px] transition-all"></div>
      </div>
    `;

    const canvasArea = document.getElementById('game-canvas-area');
    const tabBtns = root.querySelectorAll('.game-tab-btn');
    const closeToggle = document.getElementById('game-close-toggle');

    function switchGame(name) {
      activeGame = name;
      tabBtns.forEach(b => {
        if (b.dataset.game === name) {
          b.className = 'game-tab-btn px-4 py-2 rounded-xl text-xs font-semibold bg-teal-600 text-white shadow-sm transition flex items-center space-x-1.5';
        } else {
          b.className = 'game-tab-btn px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 transition flex items-center space-x-1.5';
        }
      });
      canvasArea.classList.remove('hidden');
      closeToggle.innerText = 'Hide Game';

      if (name === 'snake') renderSnakeGame(canvasArea);
      else if (name === 'quiz') renderQuizGame(canvasArea);
    }

    tabBtns.forEach(btn => {
      btn.addEventListener('click', () => switchGame(btn.dataset.game));
    });

    closeToggle.addEventListener('click', () => {
      if (canvasArea.classList.contains('hidden')) {
        canvasArea.classList.remove('hidden');
        closeToggle.innerText = 'Hide Game';
      } else {
        canvasArea.classList.add('hidden');
        closeToggle.innerText = 'Show Game';
      }
    });

    // Default start Snake Game
    switchGame('snake');

    // Start background status poller
    if (submissionId) {
      startStatusPolling(submissionId);
    }
  };

  function startStatusPolling(submissionId) {
    if (statusPollTimer) clearInterval(statusPollTimer);

    statusPollTimer = setInterval(async () => {
      try {
        const res = await fetch(`/api/submissions/${submissionId}/status`);
        if (!res.ok) return;
        const data = await res.json();

        // If grading completed
        if (data.status === 'Graded' || data.status === 'Needs Review' || data.is_published) {
          clearInterval(statusPollTimer);
          const banner = document.getElementById('grading-complete-banner');
          const badge = document.getElementById('grading-status-badge');
          if (badge) badge.innerText = 'Grading Complete!';
          if (banner) {
            banner.classList.remove('hidden');
            const txt = document.getElementById('grading-complete-text');
            if (txt) {
              txt.innerText = `Evaluated score: ${data.total_score} marks. Finish your game or click below to view results!`;
            }
          }
          if (window.showToast) {
            window.showToast("🎉 Your AI grading has completed! Click 'View Full Results' whenever you're ready.", 'success', 6000);
          }
        }
      } catch (err) {
        // Silently retry
      }
    }, 4000);
  }
})();
