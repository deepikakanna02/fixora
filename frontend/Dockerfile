# syntax=docker/dockerfile:1
# fixora dashboard: a static Vite build served by unprivileged nginx on :8080.
#   docker build -t fixora-web --build-arg VITE_API_URL=https://api.example.com frontend
# VITE_* values are read at build time and end up in the public bundle, so
# they must never hold secrets. With no API reachable the dashboard runs on
# demo data; VITE_DEMO=true makes that the default.

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG VITE_API_URL=""
ARG VITE_WS_URL=""
ARG VITE_DEMO=""
ENV VITE_API_URL=${VITE_API_URL} VITE_WS_URL=${VITE_WS_URL} VITE_DEMO=${VITE_DEMO}
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
