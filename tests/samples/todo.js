const todoInput = document.getElementById('todo-input');
const addBtn = document.getElementById('add-btn');
const todoList = document.getElementById('todo-list');
const todoCount = document.getElementById('todo-count');
const todoEmpty = document.getElementById('todo-empty');

function syncState() {
  const count = todoList.children.length;
  todoCount.textContent = String(count);
  todoEmpty.style.display = count === 0 ? 'block' : 'none';
}

function addTodo() {
  const text = todoInput.value.trim();
  if (!text) return;

  const li = document.createElement('li');
  const span = document.createElement('span');
  span.textContent = text;

  const delBtn = document.createElement('button');
  delBtn.type = 'button';
  delBtn.className = 'todo-delete btn-danger outline';
  delBtn.textContent = 'Xóa';
  delBtn.addEventListener('click', () => {
    li.remove();
    syncState();
  });

  li.appendChild(span);
  li.appendChild(delBtn);
  todoList.appendChild(li);
  todoInput.value = '';
  syncState();
}

addBtn.addEventListener('click', addTodo);
todoInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') addTodo();
});
syncState();
