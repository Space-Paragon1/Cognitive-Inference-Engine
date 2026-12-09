/* Privacy actions from Settings and the /delete-account page: export and delete.
   Export downloads what the engine writes: everything it stores about the
   student as JSON, and the whole timeline as CSV for a spreadsheet. Delete
   removes the account and all of it, and needs the password again. */
import { deleteAccount, getExport, getTimelineCsv } from "./client";

export interface DataExport {
  json: string;
  csv: string;
}

export async function exportMyData(): Promise<DataExport> {
  const [json, csv] = await Promise.all([getExport(), getTimelineCsv()]);
  return { json, csv };
}

/** With the signed-in token, or one from signing in just for this (the web page). */
export const deleteMyData = (password: string, token?: string) => deleteAccount(password, token);
