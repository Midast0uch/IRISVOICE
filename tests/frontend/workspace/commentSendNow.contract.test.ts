/**
 * "Send now" on a board comment (workspace-hub REQ-20 AC2): the comment box hands the chat one request -
 * the strand, the message and the comment - and the chat takes it once. Found 2026-12-16: the flag was
 * stored and read by nothing.
 */
import { sendCommentNow, type CommentThread } from "@/lib/workspace/boardApi"
import { requestChatTurn, takeChatTurn } from "@/lib/memory/api"

const thread: CommentThread = {
  id: "c:1", object_id: "obj:a", version: 3, anchor: { type: "part", value: "Title" }, state: "open",
  delivered: false, send_now: true, messages: [], conversation_id: "conv-7", turn_text: "On my \"Poster\" plate: darker",
}

test("the comment reaches the chat with its strand, its project and its id, once", () => {
  const page = (e: Event) => requestChatTurn((e as CustomEvent).detail) // what app/page.tsx does
  window.addEventListener("iris:open_conversation", page)
  sendCommentNow("shop", thread)
  window.removeEventListener("iris:open_conversation", page)
  expect(takeChatTurn()).toMatchObject({
    conversationId: "conv-7", send: { text: thread.turn_text, projectId: "shop", commentId: "c:1" },
  })
  expect(takeChatTurn()).toBeNull()
})

test("a comment with no strand says that it waits", () => {
  expect(() => sendCommentNow("shop", { ...thread, conversation_id: null })).toThrow(/waits/)
})
