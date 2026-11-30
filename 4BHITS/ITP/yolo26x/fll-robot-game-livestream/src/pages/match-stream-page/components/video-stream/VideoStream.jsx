import { VIDEO_STREAM_SOURCES } from "constants";
import { useEffect, useRef, useState } from "react";
import { BounceLoader } from "react-spinners";
import { capitalizeFirstLetter } from "utils";
import "./VideoStream.css";

const VideoStream = ({ teamColor, framingMode = "ambient" }) => {
	const [isVideoStreamLoaded, setIsVideoStreamLoaded] = useState(false);
	const [retryCount, setRetryCount] = useState(0);
	const imgRef = useRef(null);
	const ambientCanvasRef = useRef(null);

	useEffect(() => {
		if (isVideoStreamLoaded) {
			return;
		}
		const interval = setInterval(() => {
			if (imgRef.current && imgRef.current.naturalWidth > 0) {
				setIsVideoStreamLoaded(true);
			}
		}, 100);
		return () => clearInterval(interval);
	}, [isVideoStreamLoaded]);

	useEffect(() => {
		if (!isVideoStreamLoaded || framingMode !== "ambient") {
			return;
		}
		const drawAmbient = () => {
			const img = imgRef.current;
			const canvas = ambientCanvasRef.current;
			if (!img || !canvas || img.naturalWidth <= 0 || img.naturalHeight <= 0) {
				return;
			}
			const ctx = canvas.getContext("2d", { alpha: false });
			if (!ctx) {
				return;
			}
			try {
				ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
			} catch (_) {
				// Ignore cross-origin canvas taint if CORS headers are absent
			}
		};

		drawAmbient();
		const interval = setInterval(drawAmbient, 160);
		return () => clearInterval(interval);
	}, [isVideoStreamLoaded, framingMode]);

	const handleStreamError = () => {
		setIsVideoStreamLoaded(false);
		setTimeout(() => {
			setRetryCount((prev) => prev + 1);
		}, 2000);
	};

	const baseSrc = VIDEO_STREAM_SOURCES[teamColor];
	const streamSrc = retryCount > 0 ? `${baseSrc}?retry=${retryCount}` : baseSrc;
	const fitClass = framingMode === "cover" ? "video-stream--cover" : "video-stream--contain";

	return (
		<div className={`video-stream__wrapper video-stream__wrapper--${teamColor} children-center`}>
			{framingMode === "ambient" && isVideoStreamLoaded && (
				<canvas
					ref={ambientCanvasRef}
					width={48}
					height={48}
					className="video-stream__ambient"
					aria-hidden="true"
				/>
			)}
			<img
				ref={imgRef}
				src={streamSrc}
				crossOrigin="anonymous"
				alt={`${capitalizeFirstLetter(teamColor)} Team Video`}
				className={`video-stream video-stream--${teamColor} ${fitClass}`}
				style={!isVideoStreamLoaded ? { position: "absolute", width: 1, height: 1, opacity: 0 } : undefined}
				onLoad={() => setIsVideoStreamLoaded(true)}
				onError={handleStreamError}
			/>
			{!isVideoStreamLoaded && <BounceLoader size={100} color={`var(--color-${teamColor})`} />}
		</div>
	);
};

export default VideoStream;
