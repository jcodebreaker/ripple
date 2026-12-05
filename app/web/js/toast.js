import { $ } from './dom.js';

let timer = null;

export function toast(text, isError = false) {
  const box = $('toast');
  $('toastTxt').textContent = text;
  box.classList.toggle('err', isError);
  box.classList.add('show');
  clearTimeout(timer);
  timer = setTimeout(() => box.classList.remove('show'), isError ? 4200 : 2600);
}
