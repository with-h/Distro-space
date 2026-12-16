FROM docker.io/library/golang:1.26.12-alpine3.24 AS build
WORKDIR /app
COPY Alerts/go.mod Alerts/go.sum ./
RUN go mod download
COPY Alerts/ ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/bot .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/bot /bot
USER 65532:65532
ENTRYPOINT ["/bot"]
