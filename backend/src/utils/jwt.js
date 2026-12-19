import jwt from "jsonwebtoken";
import { env } from "../config/env.js";

const ALGORITHM = "HS256";

export const signToken = (user) =>
  jwt.sign({ sub: String(user.id), role: user.role, name: user.name }, env.JWT_SECRET, {
    algorithm: ALGORITHM,
    expiresIn: env.JWT_EXPIRES_IN,
  });

export const verifyToken = (token) => {
  const payload = jwt.verify(token, env.JWT_SECRET, { algorithms: [ALGORITHM] });
  return { id: Number(payload.sub), role: payload.role, name: payload.name };
};
