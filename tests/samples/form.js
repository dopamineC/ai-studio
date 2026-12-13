const form = document.getElementById('expense-form');
const tbody = document.getElementById('exp-tbody');
const countBadge = document.getElementById('entry-count');

function updateBadge() {
  countBadge.textContent = `${tbody.children.length} khoản`;
}

form.addEventListener('submit', (e) => {
  e.preventDefault();
  const name = document.getElementById('exp-name').value.trim();
  const amount = Number(document.getElementById('exp-amount').value || 0);
  const note = document.getElementById('exp-note').value.trim() || '—';
  if (!name || amount <= 0) return;

  const tr = document.createElement('tr');
  const td1 = document.createElement('td');
  td1.textContent = name;
  const td2 = document.createElement('td');
  td2.textContent = `${amount.toLocaleString('vi-VN')} đ`;
  const td3 = document.createElement('td');
  td3.textContent = note;

  tr.appendChild(td1);
  tr.appendChild(td2);
  tr.appendChild(td3);
  tbody.appendChild(tr);
  form.reset();
  updateBadge();
});

updateBadge();
