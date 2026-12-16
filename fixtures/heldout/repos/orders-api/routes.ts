import express from "express";
export const router = express.Router();
router.post("/orders/:id", (_req, res) => res.json({ok: true}));
