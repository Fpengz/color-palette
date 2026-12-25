import { $ } from "../../components/dom.js";

// Rename or delete one chat.
export function editChat(entry, conversations) {
  const dialog = $("#manageChat");
  const form = $("#editChat");
  const confirm = $("#confirmDelete");
  const name = $("#chatName");
  const deleting = value => {
    form.hidden = value;
    confirm.hidden = !value;
    if (dialog.open) (value ? $("#cancelDelete") : name).focus();
  };
  deleting(false);
  name.value = entry.title;
  form.onsubmit = async event => {
    event.preventDefault();
    if (!name.value.trim()) return name.focus();
    await conversations.rename(entry.id, name.value.trim());
    dialog.close();
  };
  $("#deleteChat").onclick = () => deleting(true);
  $("#cancelDelete").onclick = () => deleting(false);
  $("#eraseChat").onclick = async () => {
    await conversations.remove(entry.id);
    dialog.close();
  };
  dialog.showModal();
  name.select();
}
